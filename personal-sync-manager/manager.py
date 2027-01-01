"""Private, single-worker FreeHire personal synchronization manager (stdlib only)."""
import bisect
import copy
import fcntl
import hashlib
import json
import math
import os
import re
import secrets
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(os.getenv("MANAGER_STATE_DIR", "/sync-state"))
CONFIG = Path("/config/freehire-searches.json")
LEGACY = ROOT / "state.json"
SETTINGS = ROOT / "manager-settings.json"
RUNTIME = ROOT / "manager-runtime.json"
ACTIVE = ROOT / "manager-active-searches.json"
VERIFY = ROOT / "manager-verification.json"
BOOTSTRAP_READY = ROOT / "bootstrap-index-ready"
WEB = Path(__file__).parent
API = "https://freehire.me/api/v1"
FILTERS = ("countries", "regions", "cities", "metros", "category", "seniority",
           "employment_type", "work_mode", "skills", "domains", "source",
           "source_type", "q", "salary_min", "salary_max", "salary_currency", "salary_period", "visa_sponsorship",
           "experience_years_min", "experience_years_max", "experience_include_unspecified",
           "english_level", "posting_language", "education_level", "company_type", "company_size",
           "relocation", "posted_within_days", "open_within_days")
MAX_RESULTS = (500, 1000, 2500, 5000, 10000)
FREQUENCIES = (0, 5, 15, 30, 60, 120, 360, 720, 1440)
FULL_INTERVALS = (0, 24, 72, 168, 720)
VERIFY_INTERVALS = (0, 60, 120, 360, 720, 1440)
VERIFY_BATCHES = (10, 20, 50)
TOKEN = secrets.token_urlsafe(32)


class RateLimited(RuntimeError):
    def __init__(self, value=None):
        try:
            self.delay = max(1, int(value))
        except (ValueError, TypeError):
            try:
                self.delay = max(1, math.ceil((parsedate_to_datetime(value) -
                                                datetime.now(timezone.utc)).total_seconds()))
            except Exception:
                self.delay = 60
        super().__init__(f"Rate limited; retry in {self.delay} seconds.")


class SearchRejected(RuntimeError):
    """Invalid or over-broad adapter search: wait for a filter change or manual retry."""


def read(path, default=None):
    if not path.exists():
        return copy.deepcopy(default)
    return json.loads(path.read_text())


def save(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    temporary.chmod(0o600)
    temporary.replace(path)


def env_choice(key, default, values):
    try:
        v = int(os.getenv(key, str(default)))
        return v if v in values else default
    except ValueError:
        return default


def clean_text(value, label, maximum=300):
    if not isinstance(value, str) or len(value) > maximum or any(ord(c) < 32 for c in value):
        raise ValueError(f"Invalid {label}.")
    return value.strip()


def choice(value, options, label):
    if type(value) is not int or value not in options:
        raise ValueError(f"Invalid {label}.")
    return value


def validate(data):
    if not isinstance(data, dict):
        raise ValueError("Invalid preferences.")
    mode = data.get("mode")
    if mode not in ("global", "individual"):
        raise ValueError("Invalid schedule mode.")
    interval = choice(data.get("interval"), FREQUENCIES, "update frequency")
    full = choice(data.get("full_hours"), FULL_INTERVALS, "reconciliation frequency")
    verify_minutes = choice(data.get("verify_minutes"), VERIFY_INTERVALS, "verification frequency")
    verify_batch = choice(data.get("verify_batch"), VERIFY_BATCHES, "verification batch")
    rows = data.get("searches")
    if not isinstance(rows, list) or len(rows) > 30:
        raise ValueError("Use up to 30 personal searches.")
    searches, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid search.")
        sid = row.get("id")
        if not isinstance(sid, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", sid) or sid in seen:
            raise ValueError("Invalid or duplicate search ID.")
        seen.add(sid)
        name = clean_text(row.get("name"), "search name", 100)
        if not name or type(row.get("enabled")) is not bool:
            raise ValueError("A search needs a name and a valid enabled state.")
        raw = row.get("filters")
        if not isinstance(raw, dict) or set(raw) - set(FILTERS):
            raise ValueError("Unsupported search filter.")
        filters = {k: clean_text(v, k, 500) for k, v in raw.items()}
        filters = {k: v for k, v in filters.items() if v}
        if not set(filters) - {"posted_within_days", "open_within_days", "salary_currency", "salary_period", "experience_include_unspecified"}:
            raise ValueError("Enter at least one focused role, location or other substantive filter.")
        for key in ("salary_min", "salary_max", "experience_years_min", "experience_years_max", "posted_within_days", "open_within_days"):
            if key in filters and not re.fullmatch(r"[0-9]{1,9}", filters[key]):
                raise ValueError(f"{key} must be a non-negative whole number.")
        if "salary_min" in filters and "salary_max" in filters and int(filters["salary_min"]) > int(filters["salary_max"]):
            raise ValueError("Minimum salary cannot exceed maximum salary.")
        if "experience_years_min" in filters and "experience_years_max" in filters and int(filters["experience_years_min"]) > int(filters["experience_years_max"]):
            raise ValueError("Minimum experience cannot exceed maximum experience.")
        searches.append({"id": sid, "name": name, "enabled": row["enabled"],
                         "interval": choice(row.get("interval"), FREQUENCIES, "search frequency"),
                         "filters": filters,
                         "max_results": choice(row.get("max_results", 2500), MAX_RESULTS, "import limit")})
    return {"mode": mode, "interval": interval, "full_hours": full,
            "verify_minutes": verify_minutes, "verify_batch": verify_batch, "searches": searches}


def defaults():
    interval = env_choice("FREEHIRE_SYNC_INTERVAL_MINUTES", 15, FREQUENCIES)
    full = env_choice("FREEHIRE_FULL_RECONCILE_HOURS", 168, FULL_INTERVALS)
    rows = read(CONFIG, [])
    return validate({"mode": "global", "interval": interval, "full_hours": full,
                     "verify_minutes": 60, "verify_batch": 20,
                     "searches": [dict(row, id=uuid.uuid4().hex, enabled=True, interval=interval)
                                  for row in rows]})


def filter_fingerprint(row):
    return hashlib.sha256(json.dumps(row["filters"], sort_keys=True).encode()).hexdigest()


def fingerprint(row):
    return hashlib.sha256(json.dumps({"filters": row["filters"], "max_results": row.get("max_results", 2500)}, sort_keys=True).encode()).hexdigest()


def period(settings, row):
    return settings["interval"] if settings["mode"] == "global" else row["interval"]


def due_at(settings, row, runtime, now):
    minutes = period(settings, row)
    if not row["enabled"] or not minutes:
        return None
    state = runtime.get("searches", {}).get(row["id"], {})
    if state.get("blocked_fingerprint") == fingerprint(row):
        return None
    if state.get("fingerprint") != fingerprint(row):
        # Don't hammer a failed new/edited search on each scheduler tick.
        if state.get("attempt_fingerprint") != fingerprint(row):
            return now
    return state.get("last_attempt", 0) + minutes * 60


def full_needed(settings, row, runtime, now):
    state = runtime.get("searches", {}).get(row["id"], {})
    last = state.get("last_success", 0)
    return (not state.get("last_full") or state.get("fingerprint") != fingerprint(row)
            or now - last >= 86400
            or bool(settings["full_hours"] and now - state["last_full"] >= settings["full_hours"] * 3600))


def request_json(path, params=None):
    time.sleep(0.55)  # sequential, no bursts; respect the search pagination budget
    url = API + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "FreeHire-Personal-Sync/0.1",
                                                "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as error:
        if error.code == 429:
            raise RateLimited(error.headers.get("Retry-After")) from None
        raise


def psql(sql):
    try:
        return subprocess.check_output(
            ["psql", os.environ["DATABASE_URL"], "-X", "-v", "ON_ERROR_STOP=1", "-At", "-c", sql],
            text=True, timeout=60, stderr=subprocess.PIPE)
    except (subprocess.SubprocessError, OSError, KeyError):
        raise RuntimeError("Could not read the local job database.") from None


class Manager:
    def __init__(self):
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.queue = []
        self.previews = {}
        self.logs = []
        self.current = None
        raw_settings = read(SETTINGS) if SETTINGS.exists() else None
        self.settings = validate(raw_settings) if raw_settings is not None else defaults()
        old = read(LEGACY, {}) or {}
        self.runtime = read(RUNTIME, None)
        if self.runtime is None:
            self.runtime = {"searches": {}, "history": [], "retry_until": 0,
                            "verify_attempt": 0, "verify_cursor": "", "index_ready": bool(old.get("last_full")),
                            "index_pending": False, "index_retry": 0, "last_index": None}
            # Carry over successful initial import only if the legacy search file is unchanged.
            if (old.get("last_full") and CONFIG.is_file() and
                    old.get("config_hash") == hashlib.sha256(CONFIG.read_bytes()).hexdigest()):
                for row in self.settings["searches"]:
                    self.runtime["searches"][row["id"]] = {
                        "last_full": old["last_full"], "last_success": old["last_full"],
                        "last_attempt": old["last_full"], "fingerprint": fingerprint(row),
                        "attempt_fingerprint": fingerprint(row)}
        # Migrate old state only when the old fingerprint really describes these filters.
        # A new result cap must not erase already imported jobs or force a reset.
        for row in self.settings["searches"]:
            entry = self.runtime["searches"].get(row["id"], {})
            old_hash = filter_fingerprint(row)
            for key in ("fingerprint", "attempt_fingerprint"):
                if entry.get(key) == old_hash:
                    entry[key] = fingerprint(row)
            if entry.get("blocked_fingerprint") == old_hash:
                entry.pop("blocked_fingerprint", None)
                entry.pop("error", None)
                entry["last_attempt"] = 0
            # Estimate counts depend on query filters, not on the local cap.
            est = entry.get("estimate")
            if est and est.get("fingerprint") == old_hash:
                est["pages"] = math.ceil(min(est["count"], row["max_results"]) / 100)
        if BOOTSTRAP_READY.is_file():
            self.runtime["index_ready"] = True
        save(SETTINGS, self.settings)
        self.persist()

    def persist(self):
        save(RUNTIME, self.runtime)

    def log(self, message):
        # Never publish environment, SQL commands, or raw descriptions in the UI.
        message = str(message).strip()[:300]
        if not message:
            return
        with self.lock:
            self.logs.append({"at": time.time(), "message": message})
            self.logs[:] = self.logs[-70:]
        print(message, flush=True)

    def snapshot(self):
        with self.lock:
            runtime = copy.deepcopy(self.runtime)
            now = time.time()
            for row in self.settings["searches"]:
                state = runtime.setdefault("searches", {}).setdefault(row["id"], {})
                due = due_at(self.settings, row, runtime, now)
                state["next_due"] = max(due, runtime.get("retry_until", 0)) if due is not None else None
                state["estimate_current"] = state.get("estimate", {}).get("fingerprint") == filter_fingerprint(row)
            return {"settings": copy.deepcopy(self.settings), "runtime": runtime,
                    "current": copy.deepcopy(self.current), "queue": copy.deepcopy(self.queue),
                    "logs": copy.deepcopy(self.logs), "previews": copy.deepcopy(self.previews),
                    "token": TOKEN, "now": now,
                    "frontend_origin": os.getenv("FRONTEND_ORIGIN", "http://localhost:8090")}

    def update(self, payload):
        settings = validate(payload)
        with self.lock:
            save(SETTINGS, settings)
            self.settings = settings
            kept = {row["id"] for row in settings["searches"]}
            self.queue = [q for q in self.queue if q.get("id") is None or q["id"] in kept or q["action"] == "preview"]
            self.runtime["searches"] = {k: v for k, v in self.runtime["searches"].items() if k in kept}
            preview_id = payload.get("preview_id")
            preview = self.previews.get(preview_id) if isinstance(preview_id, str) else None
            if preview and preview.get("status") == "done":
                for row in settings["searches"]:
                    if row["id"] == preview["search_id"] and filter_fingerprint(row) == preview["estimate"]["fingerprint"]:
                        self.runtime["searches"].setdefault(row["id"], {})["estimate"] = preview["estimate"]
            self.persist()
            self.wake.set()

    def enqueue_preview(self, payload):
        if not isinstance(payload, dict) or not isinstance(payload.get("draft"), dict):
            raise ValueError("Invalid search preview.")
        with self.lock:
            settings = copy.deepcopy(self.settings)
            settings["searches"] = [payload["draft"]]
            row = validate(settings)["searches"][0]
            if len(self.queue) >= 60:
                raise ValueError("Too many queued operations.")
            preview_id = uuid.uuid4().hex
            self.previews[preview_id] = {"status": "queued", "search_id": row["id"]}
            self.queue.append({"action": "preview", "id": row["id"], "draft": row, "preview_id": preview_id})
            for old_id in list(self.previews)[:-30]:
                if self.previews[old_id]["status"] in ("done", "error"):
                    self.previews.pop(old_id, None)
            self.wake.set()
            return preview_id

    def enqueue(self, payload):
        if not isinstance(payload, dict) or payload.get("action") not in ("sync", "full", "estimate", "verify"):
            raise ValueError("Invalid operation.")
        action, sid = payload["action"], payload.get("id")
        with self.lock:
            if action == "verify":
                additions = [{"action": action, "id": None}]
            else:
                rows = [r for r in self.settings["searches"] if sid is None or r["id"] == sid]
                rows = [r for r in rows if r["enabled"] or action == "estimate"]
                if not rows or (action == "estimate" and sid is None):
                    raise ValueError("Choose an eligible search.")
                additions = [{"action": action, "id": r["id"]} for r in rows]
            for item in additions:
                if item not in self.queue and not (self.current and
                        self.current.get("action") == item["action"] and self.current.get("id") == item["id"]):
                    if len(self.queue) >= 60:
                        raise ValueError("Too many queued operations.")
                    self.queue.append(item)
            self.wake.set()

    def choose(self):
        now = time.time()
        # A failed local index update gets retried without contacting the hosted API.
        if self.runtime.get("index_pending") and now >= self.runtime.get("index_retry", 0):
            return {"action": "index", "id": None}
        if now < self.runtime.get("retry_until", 0):
            return None
        while self.queue:
            q = self.queue.pop(0)
            if q["action"] == "preview" or q["id"] is None or any(r["id"] == q["id"] and
                (r["enabled"] or q["action"] == "estimate") for r in self.settings["searches"]):
                return q
        for row in self.settings["searches"]:
            when = due_at(self.settings, row, self.runtime, now)
            if when is not None and when <= now:
                return {"action": "sync", "id": row["id"]}
        every = self.settings["verify_minutes"]
        # When all automatic search schedules are disabled, automatic verification is disabled too.
        if (every and any(r["enabled"] and period(self.settings, r) for r in self.settings["searches"])
                and now >= self.runtime.get("verify_attempt", 0) + every * 60):
            return {"action": "verify", "id": None}
        return None

    def ingest(self, mode, search=None, pending=None):
        env = dict(os.environ, FREEHIRE_SYNC_MODE=mode, FREEHIRE_SEARCHES_FILE=str(ACTIVE),
                   FREEHIRE_PENDING_CHANGES_FILE=str(VERIFY))
        if search is not None:
            save(ACTIVE, [{"name": search["name"], "filters": search["filters"], "max_results": search["max_results"]}])
        if pending is not None:
            save(VERIFY, {"events": pending})
        with self.lock:
            self.runtime["index_pending"] = True
            self.persist()
        summary, received, rate, rejected, pagination = "", None, None, None, None
        process = subprocess.Popen(["/app/ingest", "freehireapi"], env=env,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in process.stdout:
            if "HTTP 429" in line:
                match = re.search(r'Retry-After="([^"]*)"', line)
                rate = RateLimited(match.group(1) if match else None)
            if "search exceeds pagination limit" in line or "pagination limit reached" in line:
                rejected = "Search exceeds the API's 10,000-result cap. Narrow the filters."
            elif "API ignored one or more configured filters" in line or "unsupported filter:" in line:
                rejected = "FreeHire rejected one or more filters. Edit the search."
            if "freehireapi: bounded import:" in line:
                self.log(line.split("freehireapi:")[-1].strip())
            if "freehireapi: pagination:" in line:
                match = re.search(r"first_total=(\d+) last_total=(\d+) rows=(\d+) unique=(\d+) duplicates=(\d+)", line)
                if match:
                    pagination = dict(zip(("first_total", "last_total", "rows", "unique", "duplicates"), map(int, match.groups())))
                    self.log(f"Read {pagination['rows']:,} result rows; {pagination['duplicates']:,} repeats; first estimate {pagination['first_total']:,}.")
            if "ingest done:" in line:
                summary = line
            if re.search(r"freehireapi: completed .* received (\d+) jobs", line):
                received = int(re.search(r"received (\d+) jobs", line).group(1))
                self.log(f"Retrieved {received:,} distinct listings for this search.")
            if "starting search" in line or "ingest: progress" in line:
                self.log(line.split("freehireapi:")[-1].strip() if "freehireapi:" in line else "Import in progress…")
            # Full raw ingest logs remain in Docker only, not dashboard.
            print(line.rstrip(), flush=True)
        code = process.wait()
        if rate:
            raise rate
        if rejected:
            raise SearchRejected(rejected)
        if code or not summary:
            raise RuntimeError("Ingestion failed. See the Docker logs.")
        stats = dict(re.findall(r"(\w+)=([^\s]+)", summary))
        for key in ("failed", "skipped", "unreadable", "deferred", "interrupted", "cooled", "quiet"):
            if stats.get(key) != "0":
                if key == "failed":
                    raise RuntimeError("Search failed. Check filter values, the 10,000-result cap, or Docker logs.")
                raise RuntimeError(f"Incomplete ingestion: {key}.")
        if stats.get("truncated") != "false":
            raise RuntimeError("Ingestion was truncated.")
        return {"received": received, "processed": int(stats.get("ingested", "0")), **({"pagination": pagination} if pagination else {})}

    def sync_search(self, row, settings, force):
        now = time.time()
        with self.lock:
            full = force or full_needed(settings, row, self.runtime, now)
            state = self.runtime["searches"].setdefault(row["id"], {})
            state.update(last_attempt=now, attempt_fingerprint=fingerprint(row), error=None)
            state.pop("blocked_fingerprint", None)
            self.persist()
            self.current["mode"] = "full" if full else "incremental"
        self.log(f"{'Full search import' if full else 'Recent listings'}: {row['name']}")
        result = self.ingest("full" if full else "incremental", search=row)
        with self.lock:
            # Settings can change while a search is running. Keep snapshot fingerprint.
            if any(r["id"] == row["id"] for r in self.settings["searches"]):
                state = self.runtime["searches"].setdefault(row["id"], {})
                state.update(last_success=time.time(), fingerprint=fingerprint(row),
                             result=result, error=None)
                if full:
                    state["last_full"] = time.time()
                self.persist()
        return result

    def estimate(self, row, preview=False):
        result = request_json("/agent/jobs/search", dict(row["filters"], limit=1, offset=0,
                              sort="posted_at", order="desc"))
        meta = result["meta"]
        if meta.get("ignored_params") or meta.get("ignored_values"):
            raise RuntimeError("FreeHire ignored one or more filter values.")
        count = int(meta["total"])
        estimate = {"count": count, "pages": math.ceil(min(count, row["max_results"]) / 100), "at": time.time(),
                    "fingerprint": filter_fingerprint(row)}
        with self.lock:
            if not preview and any(r["id"] == row["id"] for r in self.settings["searches"]):
                self.runtime["searches"].setdefault(row["id"], {})["estimate"] = estimate
                self.persist()
        self.log(f"{row['name']}: approximately {count:,} matches.")
        return estimate if preview else {"estimate": count}

    def verify(self, settings):
        with self.lock:
            self.runtime["verify_attempt"] = time.time()
            self.persist()
            cursor = self.runtime.get("verify_cursor", "")
        rows = sorted(set(psql("SELECT external_id FROM jobs WHERE source='freehireapi' "
                               "AND closed_at IS NULL AND external_id IS NOT NULL;").splitlines()))
        # Rotate through imported open job identities (one configured provider board).
        start = bisect.bisect_right(rows, cursor)
        if start >= len(rows):
            start = 0
        batch = rows[start:start + settings["verify_batch"]]
        events, checked, unavailable = [], 0, 0
        for identity in batch:
            slug = identity.split(":", 1)[-1]
            try:
                data = request_json("/jobs/" + urllib.parse.quote(slug, safe=""))["data"]
            except urllib.error.HTTPError as error:
                if error.code in (404, 410):
                    unavailable += 1
                    continue  # no explicit closure; never guess
                raise RuntimeError(f"Job verification returned HTTP {error.code}.") from None
            if data.get("public_slug") != slug:
                raise RuntimeError("Unexpected job identifier during verification.")
            checked += 1
            if isinstance(data.get("closed_at"), str) and data["closed_at"]:
                events.append({"kind": "closed", "public_slug": slug})
        if events:
            self.ingest("changes-only", pending=events)
            VERIFY.unlink(missing_ok=True)
        result = {"checked": checked, "unavailable": unavailable, "closed": len(events)}
        with self.lock:
            self.runtime["verify_cursor"] = batch[-1] if batch else ""
            self.runtime["last_verify"] = time.time()
            self.runtime["verify_result"] = result
            self.persist()
        self.log(f"Checked {checked} local jobs; {len(events)} explicit closures; {unavailable} unavailable (left unchanged).")
        return result

    def catalogue(self):
        try:
            raw = psql("SELECT count(*) FILTER (WHERE closed_at IS NULL), count(*) "
                       "FILTER (WHERE closed_at IS NOT NULL) FROM jobs WHERE source='freehireapi';").strip()
            opened, closed = (int(x) for x in raw.split("|"))
        except (RuntimeError, ValueError):
            return
        with self.lock:
            self.runtime["catalogue"] = {"open": opened, "closed": closed, "at": time.time()}
            self.persist()

    def index(self):
        with self.lock:
            ready = self.runtime.get("index_ready")
        # A fresh database needs the initial index. Existing installations use search-drain.
        cmd = "/app/search-drain" if ready else "/app/reindex"
        self.log("Updating local search index…" if ready else "Building initial local search index…")
        result = subprocess.run([cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        print(result.stdout, flush=True)
        incomplete = ("left claimed" in result.stdout.lower() or "queueing" in result.stdout.lower()
                      or "another catalogue-wide index job is running" in result.stdout.lower())
        if result.returncode or incomplete:
            self.catalogue()
            raise RuntimeError("Index update incomplete; pending work will retry without re-downloading listings.")
        with self.lock:
            self.runtime.update(index_ready=True, index_pending=False, index_retry=0, last_index=time.time())
            self.persist()
        self.catalogue()
        return {"indexed": True}

    def loop(self):
        self.catalogue()
        while True:
            with self.lock:
                action = self.choose()
                settings = copy.deepcopy(self.settings)
                row = next((r for r in settings["searches"] if action and r["id"] == action["id"]), None)
                if action and action["action"] == "preview":
                    row = action["draft"]
                    self.previews[action["preview_id"]]["status"] = "running"
                if action:
                    label = row["name"] if row else ("Local availability check" if action["action"] == "verify" else "Search index")
                    self.current = dict(action, label=label, started=time.time())
                    self.logs = []
            if not action:
                self.wake.wait(2)
                self.wake.clear()
                continue
            started = time.time()
            error, result = None, {}
            try:
                kind = action["action"]
                if kind in ("sync", "full"):
                    result = self.sync_search(row, settings, kind == "full")
                elif kind == "estimate":
                    result = self.estimate(row)
                elif kind == "preview":
                    estimate = self.estimate(row, preview=True)
                    with self.lock:
                        self.previews[action["preview_id"]] = {"status": "done", "search_id": row["id"], "estimate": estimate}
                    result = {"estimate": estimate["count"]}
                elif kind == "verify":
                    result = self.verify(settings)
                elif kind == "index":
                    result = self.index()
            except SearchRejected as exc:
                error = str(exc)
                with self.lock:
                    if row and any(r["id"] == row["id"] for r in self.settings["searches"]):
                        self.runtime["searches"].setdefault(row["id"], {})["blocked_fingerprint"] = fingerprint(row)
            except RateLimited as exc:
                error = str(exc)
                with self.lock:
                    self.runtime["retry_until"] = max(self.runtime.get("retry_until", 0), time.time() + exc.delay)
            except urllib.error.HTTPError as exc:
                error = f"FreeHire API returned HTTP {exc.code}."
            except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
                # Avoid printing arbitrary file paths, URLs, credentials or response payloads.
                error = str(exc)[:240] if isinstance(exc, RuntimeError) else "Operation failed. See the Docker logs."
            except Exception:
                error = "Unexpected operation failure. See the Docker logs."
            with self.lock:
                if error and row and action["action"] in ("sync", "full") and any(
                        r["id"] == row["id"] for r in self.settings["searches"]):
                    self.runtime["searches"].setdefault(row["id"], {}).update(error=error)
                if error and action["action"] == "preview":
                    self.previews[action["preview_id"]] = {"status": "error", "search_id": row["id"], "error": error}
                if error and action["action"] == "index":
                    self.runtime["index_retry"] = time.time() + 60
                if error:
                    self.log(error)
                else:
                    self.log("Finished.")
                history = self.runtime.setdefault("history", [])
                history.insert(0, {"action": action["action"], "label": label, "at": started,
                                   "duration": round(time.time() - started, 1),
                                   "result": result, "error": error})
                self.runtime["history"] = history[:80]
                self.persist()
                self.current = None


def make_handler(manager):
    allowed = set(os.getenv("MANAGER_ALLOWED_HOSTS", "localhost:8091,127.0.0.1:8091").split(","))
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass
        def respond(self, code, body, content_type="application/json; charset=utf-8"):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            if isinstance(body, str):
                body = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'; script-src 'self'; style-src 'self'")
            self.end_headers()
            self.wfile.write(body)
        def trusted(self, mutate=False):
            host = self.headers.get("Host", "")
            origin = self.headers.get("Origin")
            if host not in allowed or (origin and origin != "http://" + host):
                self.respond(403, {"error": "Local access only."})
                return False
            if mutate and not secrets.compare_digest(self.headers.get("X-Sync-Token", ""), TOKEN):
                self.respond(403, {"error": "Reload the manager before changing settings."})
                return False
            return True
        def do_GET(self):
            if not self.trusted():
                return
            if self.path == "/api/state":
                self.respond(200, manager.snapshot())
                return
            files = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
                     "/styles.css": ("styles.css", "text/css"), "/country-data.js": ("country-data.js", "text/javascript")}
            if self.path in files:
                name, mime = files[self.path]
                self.respond(200, (WEB / name).read_bytes(), mime + "; charset=utf-8")
            else:
                self.respond(404, {"error": "Not found."})
        def mutate(self):
            if not self.trusted(True):
                return
            try:
                if not self.headers.get("Content-Type", "").startswith("application/json"):
                    raise ValueError("JSON request required.")
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 100000:
                    raise ValueError("Invalid request size.")
                payload = json.loads(self.rfile.read(size))
                if self.command == "PUT" and self.path == "/api/settings":
                    manager.update(payload)
                elif self.command == "POST" and self.path == "/api/action":
                    manager.enqueue(payload)
                elif self.command == "POST" and self.path == "/api/preview":
                    self.respond(200, {"preview_id": manager.enqueue_preview(payload)})
                    return
                else:
                    self.respond(404, {"error": "Not found."})
                    return
                self.respond(200, {"ok": True})
            except (ValueError, TypeError) as exc:
                self.respond(400, {"error": str(exc)[:250]})
        do_POST = mutate
        do_PUT = mutate
    return Handler


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    # Share the legacy worker's volume lock for the entire manager lifetime.
    # This prevents concurrent CLI/legacy workers on this same state volume.
    with open(ROOT / "sync.lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Another worker owns the synchronization volume. Stop it first.")
        manager = Manager()
        server = ThreadingHTTPServer(("0.0.0.0", 8091), make_handler(manager))
        threading.Thread(target=manager.loop, daemon=True).start()
        print("Personal Sync Manager listening on port 8091.", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
