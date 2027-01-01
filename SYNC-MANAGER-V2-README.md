# Personal Sync Manager v2 — update your existing Mac test

This is an upgrade for the existing FreeHire checkout and Personal Sync Manager,
not a new installation. Keep your database and synchronization volume.

## Upgrade

Stop the old scheduler before replacing the bind-mounted UI or rebuilding:

```bash
cd ~/freehire
docker compose -f docker-compose.yml -f compose.local.yml -f compose.personal-sync.yml -f compose.sync-manager.yml stop personal-sync
```

Save a private backup of the current manager directory if you have edited it:

```bash
cp -R personal-sync-manager "personal-sync-manager-backup-$(date +%Y%m%d-%H%M%S)"
```

Extract the new package. It overwrites only the manager's code files and overlay;
saved preferences live in the Docker volume, not in this archive.

```bash
unzip -o ~/Downloads/freehire-sync-manager-v2.zip
git apply --check freehire-bounded-imports.patch && git apply freehire-bounded-imports.patch
```

If the patch check fails, stop and inspect the difference rather than replacing
the adapter wholesale. The patch was checked against the exact adapter you
uploaded. It adds a small Go regression test as well.

Optional offline adapter test (no hosted API calls or real database writes):

```bash
docker run --rm -v "$PWD:/src:ro" -v freehire-go-mod:/go/pkg/mod -v freehire-go-cache:/root/.cache/go-build -w /src golang:1.27-alpine go test -buildvcs=false ./internal/ingest/sources -run '^TestFreehireAPIBoundedImport$' -v -count=1
```

Build the existing app image with the updated adapter and then restart the
manager. The app frontend source is unchanged.

```bash
docker compose -f docker-compose.yml -f compose.local.yml -f compose.personal-sync.yml -f compose.sync-manager.yml config --quiet
docker compose -f docker-compose.yml -f compose.local.yml -f compose.personal-sync.yml -f compose.sync-manager.yml up -d --no-deps --build app
docker compose -f docker-compose.yml -f compose.local.yml -f compose.personal-sync.yml -f compose.sync-manager.yml up -d --no-deps --force-recreate personal-sync
```

Open http://localhost:8091 and reload the page.

## Changes

- Search by job title/keywords directly. The search name becomes an optional label.
- Searchable multiple-country selection with ISO alpha-2 codes and human-readable names.
- Country-only and city-only modes; combined geography explicitly uses OR, not AND.
  Saved mixed-location searches remain unchanged on upgrade. Edit the search if
  you want Paris only rather than France OR Paris.
- New searches default to postings within 30 days and 2,500 results per import.
  Existing searches retain their old date and other filters, and receive a
  default cap of 2,500 if they have no cap. Change this in Edit.
- Each import uses the selected limit of 500, 1,000, 2,500, 5,000, or 10,000
  result rows, never pagination deeper than the official limit. Duplicate
  search hits may mean fewer distinct local listings. The cap applies to
  reconciliation and recent searches too. It is not a permanent local storage cap.
- Estimate matching jobs before saving an edited/new search. Preview goes
  through the same scheduler, uses one request, and the dashboard warns
  when a query exceeds 10,000. Save paused if you cannot estimate immediately.
- Closed-vocabulary option lists follow the documented API values. The country
  list is ISO-based, not a live availability ranking. Cities, skills, regions,
  languages and source values that use the API's open vocabularies remain
  editable. An estimate validates the API's accepted filters.
- Salary bounds and currency/period, job category, seniority, work arrangement,
  employment type, visa sponsorship, experience, skills and other filters are
  under More filters.
- Older jobs already stored remain in the database; no destructive migration,
  no deletion of application history. Explicitly verified closures still
  close jobs as before. Full and incremental imports remain best-effort.
- No automatic partitioning or quota bypass; separate focused searches are
  for separate genuine preferences, not bulk catalogue replication.

Official API reference: https://freehire.me/docs/api.md

## Validation and rollback

13 offline Python tests passed, including estimate queue/persistence, migration,
cap validation and the manager-to-adapter cap contract. JavaScript syntax and
HTML element references were checked. The Go patch applied and reverse-checked
against the exact uploaded adapter. A mock HTTP Go regression test is included
for you to run on your Mac; a Go compiler and working Chromium executable were
not available in this workspace. The actual container and UI still need to be
verified on your Mac.

To roll back safely, stop personal-sync, restore the previous manager code
backup, apply the reverse patch only if `git apply --reverse --check
freehire-bounded-imports.patch` succeeds, rebuild the app and recreate the
worker. Existing saved searches and database must never be removed to roll back.
