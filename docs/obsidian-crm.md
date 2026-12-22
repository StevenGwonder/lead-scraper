# Obsidian NWP CRM sync pipeline

`crm/crm_sync.py` is the reviewed source of the live importer at
`~/.hermes/scripts/crm_sync.py`; after a change is merged, copy it there. It merges eligible Warm/Hot leads from the
lead-scraper cache into Obsidian lead notes (one note per lead).

**Do not run `crm_sync.py` from a checkout** — it writes the live Obsidian
vault. Use `--dry-run` if you must test, and expect the vault check below.

## Paths

| What | Path |
|---|---|
| Live script | `~/.hermes/scripts/crm_sync.py` |
| Repo copy | `crm/crm_sync.py` (identical contents) |
| Cache (input) | `~/.hermes/scripts/local-biz-cache.json` (`--cache` overrides) |
| Vault pointer | `~/.hermes/obsidian_vault` (text file holding the vault root) |
| Vault root (live) | `/home/steven/vaults/wonder` (`--vault` overrides; fallback `~/vaults/wonder`) |
| Lead notes | `<vault>/20 - Projects/23 - North Pro Projects/Leads/` (one `.md` per lead) |
| Base (7 views) | `<vault>/20 - Projects/23 - North Pro Projects/NWP CRM - Pipeline.base` |
| Template | `<vault>/20 - Projects/23 - North Pro Projects/_templates/NWP Lead.md` |
| Sync log (wrapper hook) | `~/.hermes/scripts/logs/crm_sync.log` |

The importer refuses to run (exit 2) unless `<vault>/.obsidian` and
`<vault>/20 - Projects` both exist.

## Field ownership

| Writer | Keys |
|---|---|
| importer (`crm_sync.py`) | `type`, `lead_id`, `company`, `domain`, `trade`, `source`, `phone`, `email`, `website`, `score`, `tier`, `eligibility`, `pitch`, `scraped_at`, `last_seen`, `sherlock_verdict` + the fenced Evidence block |
| Steven | `stage`, `owner`, `next_action`, `next_action_date`, `last_contact` |
| Ari (agent) | `ari_status` |
| shared | `## Activity` — append-only at EOF |

Stages: `New` > `Contacted` > `Replied` > `Fit Call booked` > `Fit Call done`
> `Proposal` > `Won` / `Lost`.

The importer never overwrites keys it does not own or any prose outside the
Evidence block. On updates it replaces only the block delimited by
`<!-- nwp:evidence:start -->` / `<!-- nwp:evidence:end -->` (a `json` fence of
the cache record without the compressed page text).

## Rules

- **Dedupe by `lead_id`** (cache key), never by filename; **never rename a note**.
- Import scope: `lead_score.tier in (Warm, Hot)` AND `eligibility_state == eligible`.
  Low-score Warm leads (40–49) are kept and flagged in Research, never dropped.
- Skip notes modified in the last 90 s (`--force` overrides); write only when
  bytes change; atomic temp-file replace; re-read verification.
- A rerun must report `unchanged=` the current note count.

## Gate file

`~/.hermes/scripts/crm-gate.json` is an optional stop switch read at startup:

- File **absent** → sync runs.
- `{"enabled": false}` or `{"paused": true}` → sync logs `gate closed … skipping` and exits 0 without writing.
- Invalid JSON / unreadable → treated as open (runs).

Shape example (see `crm/crm-gate.json.example`):

```json
{
  "enabled": false,
  "paused": true
}
```

`*.json` is git-ignored in this repo, so the live gate file is not tracked;
only the `.example` file is committed.

## Cron wiring

- Dedicated job **`61dfae91bcd6`** (`NWP CRM sync (Obsidian leads)`),
  `no_agent: true`, `script: crm_sync.py`, schedule `20 5,13,21 * * 1-5` UTC,
  deliver `local`. It runs 20 minutes after the lead generator
  (`4b49f990a0cf`, `0 13,21,5 * * 1-5` UTC) because the generator can take
  longer than its cron window.
- Secondary hook: the final line of
  `~/.hermes/scripts/92562-local-biz-briefing.sh` runs the sync and appends to
  `~/.hermes/scripts/logs/crm_sync.log` (`|| true`, so Telegram delivery and
  the generator's exit code are unchanged).
- Hermes resolves relative `script` names under `~/.hermes/scripts/` and
  rejects paths/symlinks resolving outside it, so the live copy must remain a
  real file there (deploy by copy, not symlink to this repo).

## Verification

- `cmp ~/.hermes/scripts/crm_sync.py crm/crm_sync.py` → identical.
- `python3 -m py_compile crm/crm_sync.py` → OK.
