# FreeHire Personal — community setup

An independent, open-source personal installation of [FreeHire](https://github.com/strelov1/freehire), with a separate browser-based **Personal Sync Manager**. It is not the official hosted FreeHire service.

## Get started

**[Beginner-friendly setup guide](https://tutorial.infantmariaashwik.com/setup-freehire/)**

You do not need a GitHub account. Follow the guide, or download this repository as a ZIP and follow [the portable installation instructions](README-PORTABLE.md). Use the portable installer, rather than the upstream production deployment files.

- Choose your own job keywords, countries/cities, salary and other filters.
- Choose one update schedule or individual frequencies, including manual-only.
- Import within the selected limit; routine updates do not reset your database.
- Browse your local listings and optionally connect an AI assistant.

The source is public; your account, job database, CVs, and preferences are stored in your own local installation and are not uploaded to this repository. Requests to the upstream hosted API and optional AI providers still use their respective services. Keep your local secrets and backups private.

## Compatibility and status

RC2 preview. The previous RC1 portable stack was tested on Apple Silicon Mac with real job imports, incremental indexing, persistence and Claude Desktop/Claude Code. RC2 has additional installer fixes and offline validation; Windows, Intel Mac, Linux and a full RC2 clean install are not yet independently verified. See [the test report](TEST-REPORT.md). No guarantee of job coverage or continued availability.

## Attribution and use

This independent community setup retains the original [MIT license](LICENSE). Based on upstream commit `419eb961ff8a874ae0e2bbae03335e9831080bb0`. See [the original project README](README-UPSTREAM.md). The hosted API is subject to separate [usage terms](https://freehire.me/terms). This project distributes code only and is for individual personal, non-commercial use; it does not redistribute job listings or provide a shared service. Respect rate limits and do not mirror the catalogue. External AI services and Docker may have their own licensing/usage costs.
