# FreeHire Personal – portable RC2 validation (1 January 2027)

RC2 packaging is based on the user's committed snapshot exported as a ZIP
(commit 791f83585d0d284586cecb0f399b7526111f5813, upstream
419eb961ff8a874ae0e2bbae03335e9831080bb0). The core
Go/manager adapter and upstream web UI used by the M1 test are unchanged in RC2.
The small public setup bundle fetches the pinned upstream commit from GitHub
and overlays the required portable and personal search files. It contains no
job data, CVs, searches or credentials. The upstream MIT license remains.

## Real runtime evidence (RC1, with chmod fix)

- Fresh Mac installation: native Apple Silicon (M1 / linux/arm64), local
  project freehire-personal on ports 8100/8101, alongside old installation.
  App and web built, Typst executable ran, all services initialized, empty
  initial searches. First build ran out of host disk; freeing disk and normal
  Docker restart allowed successful build. RC2 adds a host disk preflight,
  warning at less than 30 GiB, refusal below 10 GiB; VM capacity is separate.
- User imported 1,994 indexed AI Engineer jobs in Paris and confirmed a
  correct external application destination. Incremental jobs processed
  without full reset, incremental indexing completed, settings/jobs persisted
  after restart, update interval changed to one hour. In earlier pilot an
  explicit feed closure was saved; RC1 availability checks verified the
  no-false-closure path (20 checked, 0 closed/0 unavailable).
- Claude Code via VS Code connected with local OAuth and read profile, setup,
  filters, jobs and CV matching. Claude Desktop local stdio mcp-remote bridge
  connected via browser OAuth and performed an actual search and five job
  reads; returned matching titles/companies, available salaries, local apply
  URLs and no saves/applications. No additional assistant tests requested.
- Meili feature enabling, initial index and regular indexing worked in prior
  pilot and RC1. The source-based build ran on real M1; not a certification of
  all features or all architecture manifests.

## Offline validation performed for RC2

- 16 Sync Manager Python tests: empty config, schedules, bounded filters, safe
  closure, rate-limit handling, retry, HTTP/CSRF, partial indexing.
- 7 setup tests: idempotent board and index setup, local Meili feature.
- 7 installer tests with a mocked Docker CLI: separate credentials and reuse,
  platform selection, fail before build on low disk, warn on moderate disk,
  port validation, existing-volume protection and failed builds.
- Bash syntax, JS syntax, YAML structure tested. 4 bootstrap mock tests passed (prepare/overlay, wrong commit, existing destination and bad archive). The offline checks do not run containers.
- Go regression test source included but not executed here; Docker Engine,
  matching Go toolchain and PowerShell are unavailable in packaging workspace.
- Tutorial markup, links, JavaScript syntax, and mocked-DOM interaction checks
  passed: platform selector, port validation, MCP/prompt copy, progress and
  persistence. The local browser executable was unavailable; live visual
  rendering and actual clipboard on a real browser were not verified.

## Platform and feature matrix

| Platform or feature | Status |
|---|---|
| Apple Silicon Mac, native ARM64 | RC2.1 fresh installation and job import passed |
| Intel Mac, AMD64 | Installer designed for native build, logic mocked; real machine untested |
| Windows 10/11 Docker Desktop (Linux containers) | PowerShell installer provided and reviewed; not run |
| Linux AMD64/ARM64 | Bash installer designed and mocked; real machine untested |
| Claude Desktop and Claude Code | Real Mac MCP auth and read-only search passed |
| Codex CLI, ChatGPT web | Optional guidance only; untested |
| Full CV upload/PDF generation and restore | Not demonstrated; keep master copies; no guarantee |
| Email verification/delivery | No mail service in default local package; account email flows limited |
| Source bootstrap live GitHub fetch | Exact SHA pinned; live fetch not run here. Source availability may change |

## Known limits / safe operation

This is a release candidate, not an all-platform verified release. Retain the
existing instance and .env.personal. Never use down -v or prune volumes to
troubleshoot. The public bootstrap refuses to overwrite an existing directory.
The installer refuses to replace credentials if the project already has
containers/volumes. Backup/restore, upgrades and further platform validation are
not certified; user declined testing every optional assistant. A full catalogue
mirror, public/shared service and raw data redistribution are explicitly outside
scope. Read https://freehire.me/terms and https://freehire.me/docs/api. Each user
must independently install and run their personal search; code alone is shared.

The homepage can show upstream's promotional global job count, not the local
database total. Use the manager and local search results for actual counts.


## RC2.1 validation — 2 January 2027

- Fresh Apple Silicon M1 installation completed successfully.
- All required Docker services initialized.
- Personal Sync Manager and FreeHire started without manual fixes.
- A new search successfully imported and indexed 57 jobs.
- Windows, Intel Mac and Linux remain preview platforms.
