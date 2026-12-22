# Cron / report wrapper scripts

Repo copies of the Hermes cron wrapper scripts that drive the 92562 local-biz
lead generator and the Obsidian CRM sync. The **live copies** Hermes actually
runs live in `~/.hermes/scripts/`; the files under `scripts/cron/` here are
byte-identical snapshots for review and version history.

| Repo file | Live copy | Cron job id | Job name | Schedule (UTC) | Deliver | `no_agent` |
|---|---|---|---|---|---|---|
| `scripts/cron/92562-local-biz-briefing.sh` | `~/.hermes/scripts/92562-local-biz-briefing.sh` | `4b49f990a0cf` | `92562-local-biz-briefing` | `0 13,21,5 * * 1-5` | `telegram:-1003876796934:187` | `true` |
| `scripts/cron/92562-weekly-brief.sh` | `~/.hermes/scripts/92562-weekly-brief.sh` | `2707307a7f03` | `92562-weekly-brief` | `0 6 * * 1` | `local` | `true` |
| (CRM sync — see PR adding `crm/crm_sync.py`) | `~/.hermes/scripts/crm_sync.py` | `61dfae91bcd6` | `NWP CRM sync (Obsidian leads)` | `20 5,13,21 * * 1-5` | `local` | `true` |

Job definitions come from `~/.hermes/cron/jobs.json`.

## What each wrapper does

- **`92562-local-biz-briefing.sh`** — `cd /home/steven/lead-scraper`, runs
  `python3 local-biz-92562.py --html --backup`, then runs the CRM sync hook as
  its **final line**:
  `python3 /home/steven/.hermes/scripts/crm_sync.py >> ~/.hermes/scripts/logs/crm_sync.log 2>&1 || true`.
  The job's stdout is delivered verbatim to Telegram (`no_agent: true`); the
  sync output goes to the log so Telegram delivery is unchanged. The wrapper
  exits with the generator's return code, not the sync's.
  **Coupling note:** this wrapper hard-codes the live path
  `~/.hermes/scripts/crm_sync.py`, which is tracked separately in the Obsidian
  CRM pipeline PR. Changing or moving that script affects this wrapper.
- **`92562-weekly-brief.sh`** — runs `python3 local-biz-92562.py --weekly-brief`
  (read-only, cache-only; no crawl, no send).
- **`crm_sync.py`** (job `61dfae91bcd6`) — scheduled 20 minutes after the
  generator (0 5,13,21 UTC) because the generator can run long; also invoked
  by the briefing wrapper above.

The generator stops itself at 360 s (`--deadline-seconds`), under the job's 420 s
limit. Exit code 2 means the cache file could not be read: a copy is in
`~/.hermes/scripts/reports/cache-corrupt-<time>.json`, and the newest
`cache-backup-*.json` beside it is the one to restore.

## How Hermes resolves the `script` field

Verified in `~/.hermes/hermes-agent`:

- `cron/scheduler_script.py::_resolve_script_path` resolves a relative `script`
  value against `<HERMES_HOME>/scripts/` (i.e. `~/.hermes/scripts/`) and then
  calls `.resolve()` on it, requiring the **resolved** path to stay inside
  `scripts_dir.resolve()` (symlink-escape guard). Absolute/`~` paths are
  rejected by `cron/job_args.py::_validate_cron_script_path` (which also uses
  `utils/path_safety.py::validate_within_dir`, following symlinks).
- Therefore the live `~/.hermes/scripts/` copies **cannot** be replaced by
  symlinks pointing at repo files under `/home/steven/lead-scraper/...`: the
  symlink target escapes `~/.hermes/scripts/` and the job would be rejected /
  refuse to run. Updating the live copy remains a file copy (or deploy step);
  these repo files are the reviewable source of truth.

## Do not run from a checkout

`92562-local-biz-briefing.sh` runs a live crawl and sends a Telegram report;
`crm_sync.py` writes the Obsidian vault. Both are intended to run only via
Hermes cron (or by explicit operator decision), not during repository checks.
