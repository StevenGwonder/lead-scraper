# Obsidian NWP CRM sync pipeline

`crm/crm_sync.py` is the reviewed source of the live importer at
`~/.hermes/scripts/crm_sync.py`; after a change is merged, copy it there. It writes the
$2k/month call list from the lead-scraper cache into Obsidian lead notes (one note per lead).

## What gets on the list

`retainer_fit()` in `local-biz-92562.py` decides, and the sync stores the answer as `fit`:

| `fit` | Meaning |
|---|---|
| `Retainer` | A reason now (open job, or several slow-response complaints) **and** proof of size (10+ staff, 4+ lawyers, 5+ trucks, 2+ offices, or 2+ office jobs open) |
| `Unproven` | One or both are missing; `missing` says which |
| `No` | Wrong buyer: too big, staffing firm, duplicate, or outside the area |
| `Stale` | The scraper no longer finds this business |

`need` comes from the job title (`ROLE_NEEDS`). Without one it says "Unknown" and gives a
question to ask. Website quality is never a need.

`my_call` is the owner's own verdict and beats `fit` in every view: `Yes` puts a lead on the
call list, `Small` or `No` takes it off.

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
| Base (4 views) | `<vault>/20 - Projects/23 - North Pro Projects/NWP CRM - Pipeline.base` (repo copy: `crm/`) |
| Template | `<vault>/20 - Projects/23 - North Pro Projects/_templates/NWP Lead.md` |
| Sync log (wrapper hook) | `~/.hermes/scripts/logs/crm_sync.log` |

The importer refuses to run (exit 2) unless `<vault>/.obsidian` and
`<vault>/20 - Projects` both exist.

## Field ownership

| Writer | Keys |
|---|---|
| importer (`crm_sync.py`) | `type`, `lead_id`, `company`, `domain`, `trade`, `source`, `phone`, `email`, `website`, `city`, `fit`, `why_now`, `need`, `size_proof`, `missing`, `score`, `tier`, `eligibility`, `pitch`, `scraped_at`, `last_seen`, `sherlock_verdict` (a copy of `eligibility`, not an agent's opinion) + the fenced Brief and Evidence blocks |
| Steven | `my_call`, `my_note`, any property not listed here, `stage`, `owner`, `next_action`, `next_action_date`, `last_contact` |
| Ari (agent) | `ari_status` |
| shared | `## Activity` — append-only at EOF |

Stages: `New` > `Contacted` > `Replied` > `Fit Call booked` > `Fit Call done`
> `Proposal` > `Won` / `Lost`.

The importer never overwrites keys it does not own or any prose outside its two
blocks, `<!-- nwp:brief:start -->` (the readable summary) and
`<!-- nwp:evidence:start -->` (the cache record as JSON). It compares the owner's
properties and text before and after, and refuses to write a note that would lose any.
On its first run it replaces the old `## Pitch` and `## Research` sections with the
Brief, unless a person edited them.

## Rules

- **Dedupe by `lead_id`** (cache key), never by filename; **never rename a note**.
- New notes: `fit == Retainer` AND `eligibility_state == eligible`. `--tiers Warm,Hot`
  brings back the old rule. Existing notes are kept current either way, never deleted.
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

## Deploying a change on Hermes

1. Pause: put `{"paused": true}` in `~/.hermes/scripts/crm-gate.json`.
2. Copy the `Leads` folder and `local-biz-cache.json` somewhere safe.
3. Update `~/lead-scraper`, copy `crm/crm_sync.py` to `~/.hermes/scripts/`, and replace the
   Base in the vault with the one in `crm/`.
4. `python3 local-biz-92562.py --backfill-sites 40`, repeated until it reports 0 left. This
   reads websites only and spends no searches.
5. `python3 ~/.hermes/scripts/crm_sync.py --dry-run` with the gate file removed, then without
   `--dry-run`.

## Verification

- `cmp ~/.hermes/scripts/crm_sync.py crm/crm_sync.py` → identical.
- `python3 crm/test_crm_sync.py` → all passed (throwaway vault; also part of `scripts/verify.sh`).
