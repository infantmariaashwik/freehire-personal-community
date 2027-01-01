import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import urllib.error
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/sync-state")
STATE = ROOT / "state.json"
PENDING = ROOT / "pending.json"
CONFIG = Path("/config/freehire-searches.json")

MINUTES = int(os.getenv("FREEHIRE_SYNC_INTERVAL_MINUTES", "15"))
FULL_HOURS = int(os.getenv("FREEHIRE_FULL_RECONCILE_HOURS", "168"))


class RateLimited(RuntimeError):
    def __init__(self, delay):
        self.delay = delay
        super().__init__(f"Rate limited; retry after {delay} seconds.")

def retry_delay(value):
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        try:
            target = parsedate_to_datetime(value)
            return max(1, int((target - datetime.now(timezone.utc)).total_seconds()) + 1)
        except Exception:
            return 60

def save(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2))
    temporary.replace(path)

def ingest(mode):
    env = dict(os.environ)
    env["FREEHIRE_SYNC_MODE"] = mode
    env["FREEHIRE_SEARCHES_FILE"] = str(CONFIG)
    env["FREEHIRE_PENDING_CHANGES_FILE"] = str(PENDING)

    process = subprocess.Popen(
        ["/app/ingest", "freehireapi"],
        env=env, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True
    )

    summary = ""
    rate_delay = 0

    for line in process.stdout:
        print(line, end="", flush=True)
        if "HTTP 429" in line:
            match = re.search(r'Retry-After="([^"]*)"', line)
            rate_delay = max(rate_delay, retry_delay(match.group(1) if match else None))
        if "ingest done:" in line:
            summary = line

    exit_code = process.wait()
    if rate_delay:
        raise RateLimited(rate_delay)
    if exit_code or not summary:
        raise RuntimeError("Ingestion failed.")

    stats = dict(re.findall(r"(\w+)=([^\s]+)", summary))

    for key in ["failed", "skipped", "unreadable", "deferred",
                "interrupted", "cooled", "quiet"]:
        if stats.get(key) != "0":
            raise RuntimeError(f"Incomplete ingestion: {key}")

    if stats.get("truncated") != "false":
        raise RuntimeError("Ingestion was truncated.")

def collect(state):
    rows = subprocess.check_output([
        "psql", os.environ["DATABASE_URL"], "-At", "-c",
        "SELECT external_id FROM jobs WHERE source='freehireapi';"
    ], text=True)

    known = {row.split(":", 1)[-1] for row in rows.splitlines()}
    params = {"limit": 100}

    if state.get("cursor"):
        params["cursor"] = state["cursor"]
    else:
        params["since"] = state["since"]

    events = {}
    total = 0

    max_pages = max(20, min(300, (MINUTES or 15) * 6))

    for page in range(max_pages):
        endpoint = "https://freehire.me/api/v1/jobs/changes?"
        request = urllib.request.Request(
            endpoint + urllib.parse.urlencode(params),
            headers={"User-Agent": "FreeHire-Personal-Sync/0.1"}
        )

        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                result = json.load(response)
        except urllib.error.HTTPError as error:
            if error.code == 429:
                raise RateLimited(retry_delay(error.headers.get("Retry-After")))
            raise

        total += len(result["data"])
        meta = result["meta"]

        for event in result["data"]:
            slug = event["public_slug"]

            if slug not in known:
                continue

            previous = max(
                state.get("last_seq", {}).get(slug, -1),
                events.get(slug, {}).get("seq", -1)
            )

            if event["seq"] > previous:
                events[slug] = event

        if not meta["has_more"]:
            break

        params = {"cursor": meta["next_cursor"], "limit": 100}
        time.sleep(0.5)

    print(f"Feed: {total} worldwide changes; {len(events)} relevant",
          flush=True)

    if meta.get("next_cursor"):
        save(PENDING, {
            "from_cursor": state.get("cursor"),
            "next_cursor": meta["next_cursor"],
            "events": list(events.values())
        })

def apply(state):
    if not PENDING.exists():
        return

    pending = json.loads(PENDING.read_text())

    if pending["from_cursor"] != state.get("cursor"):
        if pending["next_cursor"] == state.get("cursor"):
            PENDING.unlink()
            return

        raise RuntimeError("Pending checkpoint mismatch.")

    if pending["events"]:
        ingest("changes-only")

    sequences = state.setdefault("last_seq", {})

    for event in pending["events"]:
        slug = event["public_slug"]
        sequences[slug] = max(sequences.get(slug, -1), event["seq"])

    state["cursor"] = pending["next_cursor"]
    save(STATE, state)
    PENDING.unlink()

def cycle(force_full=False):
    with open(ROOT / "sync.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

        config_hash = hashlib.sha256(CONFIG.read_bytes()).hexdigest()

        if STATE.exists():
            state = json.loads(STATE.read_text())
        else:
            seed = Path("/config/initial-state.json")

            if seed.exists():
                state = json.loads(seed.read_text())
                state["last_full"] = time.time()
                state["config_hash"] = config_hash
            else:
                state = {
                    "since": datetime.now(timezone.utc).isoformat(),
                    "last_seq": {}
                }

            save(STATE, state)

        apply(state)

        initial = not state.get("last_full")
        full_due = (
            force_full or initial
            or state.get("config_hash") != config_hash
            or (FULL_HOURS > 0 and
                time.time() - state.get("last_full", 0) >= FULL_HOURS * 3600)
        )

        ingest("full" if full_due else "incremental")

        if initial:
            subprocess.run(["/app/reindex"], check=True)

        if full_due:
            state["last_full"] = time.time()
            state["config_hash"] = config_hash
            save(STATE, state)

        collect(state)
        apply(state)

        subprocess.run(["/app/search-drain"], check=True)
        print("Synchronization complete.", flush=True)

ROOT.mkdir(parents=True, exist_ok=True)

if "--once" in sys.argv:
    cycle("--full" in sys.argv)
else:
    while True:
        if MINUTES > 0:
            delay = max(5, MINUTES) * 60
            try:
                cycle()
            except RateLimited as error:
                delay = max(delay, error.delay)
                print(error, flush=True)
            except Exception as error:
                print(f"Synchronization postponed: {error}", flush=True)

            time.sleep(delay)
        else:
            print("Manual synchronization mode.", flush=True)
            time.sleep(3600)
