"""Idempotent local setup. Uses only this Compose stack's internal endpoints."""
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

MEILI = "http://meilisearch:7700"
STATE = Path("/sync-state")
BOARD = "fr-product"  # Stable namespace shared by the tested adapter.


def req(path, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(
        MEILI + path, data=data,
        headers={"Authorization": "Bearer " + os.environ["MEILI_MASTER_KEY"],
                 "Content-Type": "application/json"},
        method="GET" if data is None else "PATCH",
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def wait_meili():
    for _ in range(120):
        try:
            if req("/health").get("status") == "available":
                return
        except (OSError, ValueError):
            pass
        time.sleep(2)
    raise RuntimeError("Meilisearch did not become ready.")


def enable_visibility():
    data = req("/experimental-features")
    if data.get("editDocumentsByFunction") is not True:
        result = req("/experimental-features", {"editDocumentsByFunction": True})
        if result.get("editDocumentsByFunction") is not True:
            raise RuntimeError("Required Meilisearch feature was not enabled.")
    print("Local visibility updates enabled.", flush=True)


def board_status():
    # Hard-coded constants only. Never interpolate a UI field into SQL.
    sql = "SELECT status FROM boards WHERE provider='freehireapi' AND lower(board)='fr-product' AND region='' AND status IN ('pending','active');"
    result = subprocess.run(
        ["psql", os.environ["DATABASE_URL"], "-X", "-v", "ON_ERROR_STOP=1", "-At", "-c", sql],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30,
    )
    if result.returncode:
        raise RuntimeError("Could not check the board catalogue. Inspect the database container logs.")
    return result.stdout.strip()


def ensure_board():
    status = board_status()
    if not status:
        subprocess.run(["/app/add-board", "--provider=freehireapi", "--board="+BOARD,
                        "--company=Personal API searches", "--apply"], check=True, timeout=120)
        status = board_status()
    if status != "active":
        raise RuntimeError("The personal board is not active. Inspect the setup logs before retrying.")
    print("Stable personal board registered.", flush=True)


def index_exists():
    try:
        # A usable initial index has configured sortable/filterable attributes.
        settings = req("/indexes/jobs/settings")
        return {"posted_at", "created_at"} <= set(settings.get("sortableAttributes") or [])
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return False
        raise


def ensure_index():
    if not index_exists():
        subprocess.run(["/app/reindex"], check=True, timeout=1800)
        if not index_exists():
            raise RuntimeError("Initial index was not created. Inspect the reindex logs.")
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / "bootstrap-index-ready").touch(mode=0o600)
    print("Local search index ready.", flush=True)


def main():
    wait_meili()
    enable_visibility()
    ensure_board()
    ensure_index()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Exception messages from remote/API tools can include sensitive URLs.
        print("Setup failed:", str(error) if isinstance(error, RuntimeError) else type(error).__name__, flush=True)
        raise SystemExit(1)
