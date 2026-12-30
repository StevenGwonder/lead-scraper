# Lead Scraper

Local business lead generation pipeline for North Web Pro. Scrapes SearXNG for businesses in Riverside County and northern San Diego County, audits their websites, and scores **buying readiness** — not website quality.

North Web Pro **diagnoses and removes operational drag** — the manual work that
slows a business down (phone answering, scheduling, intake, follow-up, data
entry). The fix may be a process change, better use of existing software, an
integration, automation, custom software, or AI — the implementation tool is
chosen **after** the diagnosis. The pipeline ranks businesses by how much
operational drag they carry and how likely they are to act, not by how easy
they were to crawl.

## What It Does

1. **Crawls** SearXNG for local businesses across trades and admin/ops verticals (plumbing, HVAC, accounting, law, insurance, property management, recruiting, and more)
2. **Audits** each business website with deep fetching (400 KB per page, 20s timeout, /contact + /about, JSON-LD parsing, JS-shell detection)
3. **Scores** buying readiness on a 5-pillar model (see below) — only scoring what was actually observed
4. **Reports** via styled HTML (North Web Pro branding) with pitch lines, Unverified bucket, and actionable sort order

## Buying-Readiness Score (0-100)

Weights live in `SCORING` at the top of `local-biz-92562.py`. Edit there; see `PRD.md §2` for the full philosophy.

| Pillar | Max | What It Measures |
|--------|-----|-----------------|
| **Repetitive-work load** | 35 | Admin/ops trade (+25); appointment trade with no booking system (+10); observed load such as 24/7 lines, multi-city service or crews (up to +28); more than one phone line (+8) |
| **Named pain** | 25 | Responsiveness complaints in ≥2 results that are confirmed to be about this business |
| **Growth & budget** | 25 | Hiring an automatable role (+25 on its own site, +15 elsewhere); generic hiring (+12/+6, never less than the trade prior); trade prior (admin +8, appointment +5); size stated on its own site, such as staff, trucks or offices (+20) |
| **Digital footing** | 15 | Website score gap, fax, outdated email. A site we could not read earns nothing |
| **Contactability** | gate | No phone AND no email → tier capped at Cold |

**Whose evidence is it?** Every hiring/review row is stamped `entity_match`: `strong`
(own domain, own phone, or full distinctive name plus a place in our area), `weak`
(shown, never scored or pitched) or `reject` (a namesake elsewhere). Only `strong` scores.

**What text counts?** Load signals and job roles are read from the text a visitor sees,
not from scripts or styles. Platforms found on the site (ServiceTitan, AppFolio, …) are
shown as "runs …" and earn no points.

### Tier rules

- **Hot** = contactable AND (named pain OR automatable-role hiring OR verified admin/ops OR substantial observed load) AND total ≥ 65
- **Warm** = contactable AND total ≥ 40
- **Cold** = everything else, including any non-contactable business
- **Unverified** = site unreadable + no external signal + no contact info — collapsed in the report

Every Hot/Warm card shows a **"Pitch this:"** line derived from the top signal, not raw scoring internals.

## Architecture

- **Incremental crawler**: 16 query groups (0-15) rotate, one per run, at most 8 queries each with 6-second delays. Groups 0-7 cover the Murrieta/Temecula core, 8-15 the rest of the service area. At 3 runs per weekday a full rotation takes 5-6 weekdays.
- **Service area**: the `SERVICE_AREA` table at the top of the script. A published address decides first, then the business's own domain or name, then the area code. Out-of-area businesses go to research, they are not deleted.
- **Signal sweep**: 12 hiring/review checks per run; one firm in three is an overdue re-check (14 days). A failed search leaves the firm unchecked and due.
- **Time limit**: `--deadline-seconds` (default 360, env `LEAD_SCRAPER_DEADLINE_SECONDS`) ends a crawl cleanly before the 420 s cron kill. Finds and rotation are saved right after discovery.
- **Zero LLM tokens at runtime**: All Python, deterministic. Runs via Hermes cron with `no_agent: true`. The optional AI reviewer (SGW-940) is opt-in, advisory, and never required for a report.
- **JSON cache**: `~/.hermes/scripts/local-biz-cache.json`, written atomically. If it cannot be read, the run saves a copy as `reports/cache-corrupt-<time>.json` and exits 2; it never starts over from empty.
- **Retention**: only businesses we read and scored Cold are pruned, 7 days after they last appeared in a search. Hot/Warm are kept while they hold that tier and 180 days after; never-read ones are kept; unreadable ones for 180 days. Signals and groups are pruned after 14 days.
- **HTML reports**: Dark North Web Pro branded, written to `~/.hermes/scripts/reports/`
- **pip allowed**: Install on Hermes before use; justify any new dep against what stdlib already does

## AI review (SGW-940)

Grounding rules: the deterministic pipeline and report are fully functional with AI **disabled** — the engine has zero LLM runtime dependence by default. `--ai-review` is an explicit opt-in second-pass pass over the top N eligible/research candidates (bounded, score-ordered).

- Env: `AI_REVIEW_BASE_URL` (default `https://ollama.com/v1`, OpenAI-compatible `/chat/completions`), `AI_REVIEW_MODEL`, optional `AI_REVIEW_API_KEY`, `AI_REVIEW_MAX_CANDIDATES` (default 15), `AI_REVIEW_MAX_TOKENS`, `AI_REVIEW_TIMEOUT`. Unconfigured → log one line, skip, exit 0.
- Output contract per prospect: `decision` (priority/research/watch/reject/abstain), `confidence`, `evidence_refs[]`, `bottleneck_hypothesis` (labeled), `why_now`, `recommended_first_offer`, `email_draft`, `phone_opener`, `missing_evidence[]`, `abstain_reason` — stored under `biz["ai_review"]` with model/provider/latency/tokens metadata.
- Anti-fabrication: `evidence_refs` must map to evidence actually captured on the record; a `priority` verdict without substantive evidence (verified site read, automation gaps, hiring/review evidence, provider corroboration) is downgraded to abstain. The reviewer NEVER changes `lead_score` or `eligibility_state` — it is advisory only. No outbound writes.
- Deployment host is not decided here (Tahoe pending its runtime audit); the module is host-agnostic stdlib.

## Weekly brief (SGW-926)

`--weekly-brief` writes a compact, owner-ready outreach pack to
`~/.hermes/scripts/reports/weekly-brief-YYYYMMDD.html` — read from cache
only (no crawl, no network, no send). Run it once a week by cron; it is
opt-in and never auto-runs.

- **≤ 10 priority prospects**, `--weekly-top N` to shrink (still ≤ 10).
- **Eligible only** — SGW-941 rejected records never appear; weak-evidence
  records (no phone, no site gaps, no hiring/review signals) are omitted.
- **Score-ordered** by deterministic `lead_score`; AI decisions (SGW-940)
  are applied **when present**: `priority` sorts first, `reject` excludes,
  `abstain` is kept with a **watch** label. With AI off, every card is
  labeled **deterministic fallback** and copy is derived from
  `lead_score.reasons` + `pitch_for()` + evidence gaps — the brief is fully
  functional with AI disabled.
- **No invented facts**: owner/decision-maker is shown as *unknown / not
  captured* (the engine never captures owner names), no revenue, and
  complaints are never stated beyond captured review signals.
- Per-prospect: why it made the list (2-4 traceable signals with refs),
  labeled bottleneck hypothesis, likely business impact, recommended first
  diagnostic, verified contact paths only, one evidence-specific email
  draft (e.g. booking gap → "missed calls" angle), one phone opener, and a
  **next action / date / channel** — what is due next, not just what the
  crawler found.
- No new dashboard: this is a separate compact HTML file in the same
  reports dir; the daily report and all other behavior are unchanged.

## Eligibility gate (SGW-941)

Before any business can be owner-facing, it must pass a deterministic gate:
- **rejected** — government/public agencies, corporate locator/job subdomains
  (`agents.*`, `jobs.*`, `careers.*`), national-enterprise branches (parent
  platform is not the prospect), and directory/SEO listings. These never enter
  the cache at crawl time and are swept to Cold (score 0, evidence preserved)
  on every load.
- **research** — no verified contact path yet, no domain/identity to verify, or
  evidence that it is outside the service area. Routed to the collapsed "Research Needed" report section, never Warm.
- **eligible** — distinct local operating business with a contact path.

The gate re-runs on every cache load, so junk that slips crawl-time checks is
caught on the next run. `eligibility_state` / `eligibility_reason` are
persisted per record for debugging.

## Sources (SGW-925)

- **SearXNG (localhost:8888)** is the default and only **required** source —
  discovery, website audit, hiring/review signals, buying signals.
- **Google Places identity enrichment is dormant.** It activates only when
  `GOOGLE_PLACES_API_KEY` is set **and** `--places` is passed (bounded by
  `PLACES_MAX_PER_RUN`); without a key it logs one line and exits 0 with zero
  requests. Provider evidence is stored under `provider_evidence` as neutral
  corroboration only — it is **not** enabled for scoring or routing yet,
  pending the benchmark comparison required by
  `docs/source-audit-2026-08.md`. **No provider is locked in.**

## Website site check (sub-input, not the headline metric)

The 0-5 site check is a sub-input to Digital Footing, not the primary ranking. A great website doesn't disqualify a lead — a business can have a beautiful site and still drown in manual intake.

| Points | Check |
|--------|-------|
| +1 | Mobile viewport |
| +1 | Click-to-call (tel:) |
| +1 | Contact page |
| +1 | 200+ words of content |
| +1 | Booking or live chat |

## Usage

```bash
# Crawl + generate HTML report
python3 local-biz-92562.py --html --backup

# Generate HTML from cache only (no crawl)
python3 local-biz-92562.py --briefing --html

# Weekly owner-ready prospect brief (SGW-926): cache-only, no crawl/send
python3 local-biz-92562.py --weekly-brief            # max 10, default
python3 local-biz-92562.py --weekly-brief --weekly-top 5   # fewer, still ≤10

# Generate text briefing from cache
python3 local-biz-92562.py --briefing

# Force a specific query group (0-15)
python3 local-biz-92562.py --group 0 --html

# Repository checks: no network, no live file written
scripts/verify.sh

# Manual repairs (network; save the cache; run outside cron times)
python3 local-biz-92562.py --backfill-sites 40    # re-read sites audited under old rules; repeat until 0 left
python3 local-biz-92562.py --reverify-phones 20
```

### Labeling leads

`python3 scripts/make-label-sheet.py --cache ~/.hermes/scripts/local-biz-cache.json --out label-sheet.html`
writes a page with 40 mixed businesses and no scores. Open it, mark each one "Would call",
"Maybe" or "No", and click **Download labels**. The cache is only read.

## Cron Configuration

```yaml
# Hermes cron job (already configured)
job_id: 4b49f990a0cf
name: 92562-local-biz-briefing
schedule: "0 13,21,5 * * 1-5"  # UTC
deliver: telegram:-1003876796934:187
no_agent: true
script: 92562-local-biz-briefing.sh  # runs local-biz-92562.py --html --backup, then the CRM sync
```

Delivery: the cron job's stdout is delivered as a text line (the script
deliberately emits no MEDIA: tag on stdout); the HTML file attachment is sent
by the script itself via `hermes send` to the same target (`REPORT_TARGET` in
`local-biz-92562.py`): `telegram:-1003876796934:187` (North Web Pro Reports
thread). The old target `telegram:-1003913783231:11` is retired. One target,
one file-delivery owner.

## Tech Stack

- Python 3 (pip allowed; install deps on Hermes before use)
- SearXNG (localhost:8888) for search
- JSON cache with tier-aware TTL
- HTML/CSS inline for reports (no external assets)

## Legacy

The `legacy/` folder contains the older construction lead scout and AI employee prospect finder pipelines. Paused and replaced by the unified local-biz scout.

## License

© North Web Pro
