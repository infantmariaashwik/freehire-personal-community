# FreeHire Personal — portable installation (RC2)

**Start here.** This is a private, source-based release candidate for personal
job searches. It bundles the original open-source FreeHire application and the
separate Personal Sync Manager. It does not contain a job database, personal
searches, account credentials or CVs. The original software is MIT-licensed;
see LICENSE and the upstream project at https://github.com/strelov1/freehire.

## 1. Install Docker

- **Windows:** Docker Desktop, using Linux containers (WSL 2 backend).
- **Mac (Intel or Apple Silicon):** Docker Desktop for your Mac.
- **Linux:** Docker Engine and the Docker Compose v2 plugin, with your user
  authorized to run Docker.

Start Docker. You do not need to install Go, Python, PostgreSQL, Node.js or
Meilisearch separately on your computer. An internet connection is necessary
for the initial build and hosted API updates. As a starting point, allow
around 8 GB of available Docker memory and at least 30 GB of free disk space, if
possible; actual needs depend on the build and number of jobs. Docker Desktop
has its own licensing conditions; this project is intended for personal use.

Official installers: https://docs.docker.com/get-docker/

## 2. Extract the ZIP and run the installer

Extract the entire archive, not just the installer, into a local folder (not
a cloud-synced or network directory). Keep the new folder and its configuration.

### macOS or Linux

If you extracted it in Downloads:

```bash
cd ~/Downloads/freehire-personal-portable
bash install.sh
```

If you already have FreeHire on ports 8090/8091, use this **instead** for a separate test:

```bash
bash install.sh --web-port 8100 --manager-port 8101
```

### Windows

Extract the ZIP in Downloads. Open PowerShell in that folder:

```powershell
cd "$HOME\Downloads\freehire-personal-portable"
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

Review the script first; the execution-policy setting applies only to this
PowerShell process. It does not change the machine-wide policy. If the ports
are already taken, pass `-WebPort 8100 -ManagerPort 8101` after the script name.

The small setup ZIP fetches the pinned FreeHire commit and prepares this folder in your home directory. If you have already run setup.sh or setup.ps1 you do not need to extract a second archive or run an installer again unless it failed.

The installer checks installation-drive free space (it refuses below 10 GiB and warns below 30 GiB); Docker Desktop's VM may have a separate disk limit. On Windows the WSL disk may also live elsewhere. The macOS/Linux Docker engine check times out after 30 seconds; on Windows, Ctrl+C if Docker hangs. Start/restart Docker Desktop normally if needed, and keep all volumes.

The installer detects the architecture of the local Docker Linux daemon and
selects amd64 or arm64 accordingly. It generates random local database,
Meilisearch and authentication secrets once, builds both app images, starts
the database and internal services, registers the personal board, enables
incremental visibility updates, prepares the search index and launches the
manager. The first build can take several minutes; do not close Docker.

**Release candidate:** a fresh RC1 installation was tested on an Apple Silicon Mac (native arm64, after a macOS chmod fix). RC2 includes that fix and improved preflight checks, but the new bootstrap and RC2 Docker build have not been tested end to end. Intel Mac, Windows and Linux remain unverified. If a native image fails to build on Apple Silicon,
send the error. A new, empty installation can explicitly choose
`--platform linux/amd64` (PowerShell: `-Platform linux/amd64`) when Docker
supports emulation. Do not change platform against existing database volumes;
do not delete volumes to troubleshoot.

## 3. Open the two local websites

| Site | Default | Separate test |
|---|---|---|
| FreeHire | http://localhost:8090 | http://localhost:8100 |
| Personal Sync Manager | http://localhost:8091 | http://localhost:8101 |

Start with the Sync Manager. No jobs will be downloaded until you configure a
personal search. The other site is where you browse and apply for jobs.
The manager's Open FreeHire link follows your configured local port.

## 4. Set your first search

1. Click **Add search**. Enter job keywords (e.g. Product Manager), optionally
   a custom search label, and one or more countries. Select a city-only search
   if you want Paris rather than all of France. Country + city is OR, not AND.
2. Choose filters such as category, job age, seniority, employment type, work
   mode, salary, skills or visa sponsorship under **More filters**.
3. Choose how many matching result rows to read (500–10,000). Click **Estimate**.
   If a query exceeds 10,000 results, narrow it using genuine preferences, or
   create a few separate, focused searches for different roles/locations. Do
   not use repeated slices to copy the hosted catalogue.
4. Save the search; an active search with no successful initial import will
   perform its first bounded full import. Use **More / Full import** (or
   **Reconcile all now**) if you want to run the bounded reconciliation manually.
5. Check Activity for returned rows, repeated results, distinct postings
   retrieved, and index progress. Then browse your local jobs on FreeHire.

A long search may take minutes. Estimated matches come from a live API and
are not a promise of how many unique jobs can be stored. Ranking, concurrent
updates, duplicate results and overlap with earlier searches all affect the
number of new jobs. The dashboard's imported open jobs count covers all
previously saved searches, not just the currently selected search. Keyword
search is not an exact title filter.

## 5. Change synchronization anytime

In the manager's **Update schedule**, choose the same frequency for all saved
searches or individual frequencies. Options range from 5 minutes to daily or
manual only. Default: 15-minute recent searches, weekly bounded reconciliation
and separate hourly checks of a small rotating batch of already imported jobs.

The manager runs only while Docker and your computer are running. Recent
searches check the recent window, update existing jobs by their stable IDs,
and add previously unseen jobs. It does not reset or delete your database.
Full reconciliation uses your selected filters and cap, not an unrestricted
crawl. Overlapping searches do not intentionally create separate copies of the
same upstream posting. The worker uses one sequential request stream for
hosted searches and backs off on rate limiting. Job verification closes only
explicitly reported closed listings; unavailable or missing results are not
treated as a confirmed closure. Neither complete catalogue coverage nor
instant expiry tracking is guaranteed.

Searches, priorities, filters, import caps, schedules, and pause/resume are
editable whenever you like. Pausing or removing a search does not remove its
previously imported jobs.

## Privacy and optional AI

Only the two browser ports are exposed on loopback. PostgreSQL, Redis,
Meilisearch and the local S3-compatible service remain internal to the Compose
network. Do not publish this stack through a tunnel or open its ports publicly.
Keep `.env.personal` and your Docker data private; the file contains generated
secrets, and may contain an optional AI key. This is a single-user local install,
not a hardened multi-user hosting service.

A local account, job browsing and filtering require no LLM key or paid AI
subscription. Some AI-assisted CV/matching/assistant features require a model;
if enabled, external model services may charge and receive submitted data.
No AI configuration is included by default. Optional settings in
`.env.personal` are `FHP_LLM_BASE_URL`, `FHP_LLM_API_KEY`, `FHP_LLM_MODEL`
and `FHP_ASSISTANT_MODEL`; restart after changing them. Do not send secrets
to chat or screenshots. The original homepage's global promotional job
count is inherited upstream text, not your locally downloaded total. Use the
manager's imported count and local search results instead. Some upstream
enrichment metadata may be absent from API results.

FreeHire software and the public hosted API/data are distinct. Follow the
hosted API's current conditions, limits and intended personal/noncommercial
usage; consult https://freehire.me/docs/api and https://freehire.me/terms. Each person must run this for their own personal, non-commercial use; a shared or offered job-posting service requires an appropriate API data plan even if free. No catalogue redistribution,
rate-limit circumvention or guarantee of availability is part of this package.

## Connect an AI assistant (optional)

Create/sign in to your local FreeHire account if required. The MCP connection
uses local authentication. Email verification may say delivery is unavailable
because the portable stack does not configure an email sender; do not bypass
verification. Normal browsing and the tested MCP flows worked without email
delivery. Recovery or other features requiring email may not work.

Open your local FreeHire /mcp page and copy its MCP endpoint (default
http://localhost:8090/api/v1/mcp). Do not use the official hosted connector's
one-click buttons if you intend to query your private local copy.

Claude Code via VS Code and Claude Desktop were both tested on M1 Mac with
browser authentication and read-only job searches. Claude Desktop requires a
local MCP bridge to the HTTP endpoint, not a remote cloud connector. A
third-party mcp-remote bridge was tested; no custom extension was necessary.
Codex CLI can be configured locally if installed, but we have not tested it.
ChatGPT in a browser cannot simply reach your localhost; a compatible secure
MCP tunnel/connection is required, and availability/authorization are not
verified. Keep this optional. AI providers can have usage limits or charges and
receive the tool outputs and files you choose to provide.

Ask your preferred AI assistant rather than manually editing unfamiliar
configuration files. Copy this prompt and substitute your actual MCP URL:

> I installed FreeHire locally with Docker. My personal MCP endpoint is
> http://localhost:8090/api/v1/mcp. Ask what operating system and AI
> application/version I use, then guide me one step at a time with commands and
> clicks appropriate to my device. Check prerequisites first. Back up my
> configuration and preserve existing servers. Do not request tokens, passwords,
> or my full configuration, and do not expose my local service to the public
> internet. Guide me through the browser authentication and a read-only search.
> If my client cannot connect directly, explain the limitation and a safe
> alternative; do not disable authentication.

Read-only test: "Find five AI Engineer jobs in Paris using my local FreeHire
server. Include the company, salary if listed and application link. Do not
save any jobs or submit applications." Change role/city for your own preferences.

## Stop, resume and troubleshooting

In your same extracted folder, the following commands work in Terminal
and PowerShell. No existing project is removed or modified by these commands.

```
docker compose --project-name freehire-personal --env-file .env.personal -f compose.portable.yml ps -a
docker compose --project-name freehire-personal --env-file .env.personal -f compose.portable.yml logs --tail 80 setup app personal-sync web
```

Pause the entire portable instance while preserving data:

```
docker compose --project-name freehire-personal --env-file .env.personal -f compose.portable.yml stop
```

Resume:

```
docker compose --project-name freehire-personal --env-file .env.personal -f compose.portable.yml up -d --no-build
```

If the first install fails, do not delete the data or credentials. Capture
the last relevant error and share it with secrets removed. Re-running the
installer from the same directory retains its credentials, project, search
preferences and named volumes; it rechecks initial setup. This is a
same-version installation/retry workflow, not an automatic migration to a
different upstream database schema.

## Data and backups

The Docker project is named `freehire-personal` (different from the prior
`freehire` test). Persistent project volumes hold PostgreSQL data, the search
index, the manager state and local S3-compatible object storage. Keep
`.env.personal` with backups and protect it. Back up the database and volumes
before replacing the source or upgrading; use Docker volume backups and a
PostgreSQL logical dump, with the appropriate private destination and stopped
writers for a consistent snapshot. Test restore before relying on backups.
The new object-store persistence configuration needs a real CV upload/restart
test; do not rely on it as the sole copy of your CVs. Do not run `down -v`,
volume prune or volume deletion for routine stop, rebuild or troubleshooting.

See TEST-REPORT.md for the exact validation status and known limitations.
