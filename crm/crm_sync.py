#!/usr/bin/env python3
"""NWP CRM sync: local-biz-cache.json -> Obsidian lead notes (one note per lead).

Ownership:
  importer owns: type, lead_id, company, domain, trade, source, phone, email,
                 website, score, tier, eligibility, pitch, scraped_at, last_seen,
                 sherlock_verdict  + the fenced Evidence block.
  Steven owns:   stage, owner, next_action, next_action_date, last_contact
  Ari owns:      ari_status
  shared:        ## Activity (append-only, EOF)

Rules: dedupe by lead_id, never rename a note, never overwrite non-owned keys or
prose, write only when bytes change, atomic replace, re-read verification.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

CACHE = Path(os.path.expanduser("~/.hermes/scripts/local-biz-cache.json"))
GATE = Path(os.path.expanduser("~/.hermes/scripts/crm-gate.json"))
POINTER = Path(os.path.expanduser("~/.hermes/obsidian_vault"))
LEADS_REL = "20 - Projects/23 - North Pro Projects/Leads"

STAGES_CLOSED = {"Won", "Lost"}
TARGET_TIERS = {"Warm", "Hot"}

OWNED = [
    "type", "lead_id", "company", "domain", "trade", "source", "phone", "email",
    "website", "score", "tier", "eligibility", "pitch", "scraped_at", "last_seen",
    "sherlock_verdict",
]
NEW_DEFAULTS = {
    "stage": "New",
    "owner": "Steven",
    "next_action": "",
    "next_action_date": "",
    "last_contact": "",
    "ari_status": "not_contacted",
}

EV_START = "<!-- nwp:evidence:start -->"
EV_END = "<!-- nwp:evidence:end -->"

BAD_FS = re.compile(r'[\\/:*?"<>|#^\[\]\r\n\t]')


# ── helpers ─────────────────────────────────────────────────────────────
def log(msg: str) -> None:
    print(f"[crm_sync] {msg}", flush=True)


def vault_root(cli: str | None) -> Path:
    if cli:
        return Path(cli).expanduser()
    if POINTER.exists():
        p = POINTER.read_text(encoding="utf-8").strip()
        if p:
            return Path(p).expanduser()
    return Path(os.path.expanduser("~/vaults/wonder"))


def gate_ok() -> bool:
    """Optional stop switch. Absent file = run. Contents: {"enabled": false} or {"paused": true}."""
    if not GATE.exists():
        return True
    try:
        d = json.loads(GATE.read_text(encoding="utf-8"))
    except Exception:
        return True
    if d.get("enabled") is False or d.get("paused") is True:
        return False
    return True


def yq(v) -> str:
    """YAML scalar, deterministic. Empty -> "" (never fabricated)."""
    if v is None or v == "":
        return '""'
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    s = str(v)
    # plain if safe, else JSON-quoted (valid YAML double-quoted scalar)
    if re.fullmatch(r"[A-Za-z0-9_./@ +()-]{1,80}", s) and not s.startswith((" ", "-")) and ": " not in s:
        return s
    return json.dumps(s, ensure_ascii=False)


def parse_fm(text: str) -> tuple[dict, str]:
    """Parse top-level scalar frontmatter -> (dict, body). Values kept as raw strings."""
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end == -1:
        return {}, text
    block = text[4:end]
    body = text[end + 5:]
    out: dict[str, str] = {}
    for line in block.splitlines():
        if not line.strip() or line.startswith((" ", "\t", "#", "-")):
            continue
        if ":" not in line:
            continue
        k, _, raw = line.partition(":")
        raw = raw.strip()
        if raw.startswith('"'):
            try:
                val = json.loads(raw)
            except Exception:
                val = raw.strip('"')
        elif raw.startswith("'") and raw.endswith("'"):
            val = raw[1:-1]
        else:
            val = raw
        out[k.strip()] = val
    return out, body


def slug_name(name: str, lead_id: str) -> str:
    s = BAD_FS.sub("", name or "").strip()
    s = re.sub(r"\s+", " ", s)
    s = s.rstrip(". ")
    if len(s) > 80:
        s = s[:80].rstrip()
    return s or lead_id


def first(v, default=""):
    if isinstance(v, list):
        return v[0] if v else default
    return v if v not in (None, "") else default


def build_pitch(rec: dict) -> str:
    trade = rec.get("trade") or "Local business"
    sq = rec.get("site_quality") or {}
    ls = rec.get("lead_score") or {}
    # A CRM or mailing tool rarely shows on a homepage, so its absence there is not
    # something to tell a prospect. "runs <platform>" is context, not a gap.
    gaps = [g for g in sq.get("automation_gaps") or []
            if not g.startswith(("no CRM", "no marketing", "runs "))]
    reasons = [re.sub(r"\s*\(\+?\d+\)\s*$", "", r).strip() for r in (ls.get("reasons") or [])]
    bits = []
    if gaps:
        bits.append(", ".join(gaps[:3]))
    if reasons:
        bits.append(reasons[0])
    if not bits:
        bits.append("local lead, review before outreach")
    return f"{trade} — {'; '.join(bits)}"


def unconfirmed(row: dict) -> str:
    """Search rows the engine could not tie to this business are shown, labelled."""
    match = row.get("entity_match")
    return "" if match in (None, "strong") else " _(not confirmed as this business)_"


def build_evidence(rec: dict) -> str:
    sq = rec.get("site_quality")
    if isinstance(sq, dict) and "text_gz" in sq:     # compressed page text: unreadable in a note
        rec = {**rec, "site_quality": {k: v for k, v in sq.items() if k != "text_gz"}}
    return json.dumps(rec, indent=2, sort_keys=True, ensure_ascii=False, default=str)


def owned_frontmatter(lead_id: str, rec: dict, existing: dict) -> list[tuple[str, str]]:
    """Ordered (key, rendered) pairs. Existing non-empty owned values the importer generated
    before are refreshed from the cache; Steven/Ari keys are NEVER touched."""
    ls = rec.get("lead_score") or {}
    sq = rec.get("site_quality") or {}
    domain = first(rec.get("own_domains")) or first(rec.get("dir_domains")) or (rec.get("url") or "")
    website = f"https://{domain}" if domain and not str(domain).startswith("http") else str(domain)
    pairs = [
        ("type", "lead"),
        ("lead_id", lead_id),
        ("company", rec.get("name") or lead_id),
        ("domain", domain),
        ("trade", rec.get("trade") or ""),
        ("source", "lead-scraper"),
        ("phone", first(rec.get("phones")) or first(sq.get("phones"))),
        ("email", first(rec.get("emails")) or first(sq.get("emails"))),
        ("website", website),
        ("stage", existing.get("stage") or NEW_DEFAULTS["stage"]),
        ("owner", existing.get("owner") or NEW_DEFAULTS["owner"]),
        ("next_action", existing.get("next_action", "") or ""),
        ("next_action_date", existing.get("next_action_date", "") or ""),
        ("last_contact", existing.get("last_contact", "") or ""),
        ("score", ls.get("score", "")),
        ("tier", ls.get("tier") or ""),
        ("eligibility", rec.get("eligibility_state") or ""),
        ("pitch", build_pitch(rec)),
        ("scraped_at", (rec.get("first_seen") or "")[:10]),
        ("last_seen", (rec.get("last_seen") or "")[:10]),
        ("sherlock_verdict", rec.get("eligibility_state") or ""),
        ("ari_status", existing.get("ari_status") or NEW_DEFAULTS["ari_status"]),
    ]
    return [(k, yq(v)) for k, v in pairs]


def research_body(rec: dict) -> str:
    ls = rec.get("lead_score") or {}
    sq = rec.get("site_quality") or {}
    lines = ["## Research", "", "### Sherlock verdict", ""]
    lines.append(f"- Verdict: **{rec.get('eligibility_state', '')}** — {rec.get('eligibility_reason', '') or 'n/a'}")
    lines.append(f"- Score: **{ls.get('score', '')}** ({ls.get('tier', '')}) — dimensions {json.dumps(ls.get('dimensions', {}), ensure_ascii=False)}")
    for r in ls.get("reasons") or []:
        lines.append(f"- Why: {r}")
    if ls.get("tier") == "Warm" and isinstance(ls.get("score"), (int, float)) and ls["score"] < 50:
        lines.append(f"- **Low-score flag:** Warm at {ls['score']} — near the 40 Warm threshold; keep, deprioritize vs higher scores.")
    lines.append("")
    lines.append("### Site")
    lines.append("")
    lines.append(
        f"- Status: {sq.get('status', 'n/a')} · score {sq.get('website_score', 'n/a')}/10 · "
        f"platform {sq.get('platform', 'n/a')} · {sq.get('words', 'n/a')} words"
    )
    if sq.get("automation_gaps"):
        lines.append(f"- Automation gaps: {', '.join(sq['automation_gaps'])}")
    if sq.get("load_signals"):
        for s in sq["load_signals"]:
            lines.append(f"- Load signal: {s.get('name')} (+{s.get('weight')}) — {s.get('reason')}")
    if sq.get("has_platform"):
        lines.append(f"- Runs on: {', '.join(sq['has_platform'])}")
    if sq.get("has_crm") or sq.get("has_booking_system"):
        lines.append(f"- Detected: CRM {sq.get('has_crm')} · booking {sq.get('has_booking_system')}")
    lines.append("")
    lines.append("### Signals")
    lines.append("")
    hs = rec.get("hiring_signals") or []
    rs = rec.get("review_signals") or []
    if hs:
        for h in hs[:5]:
            lines.append(f"- Hiring: [{h.get('title', 'job')}]({h.get('url', '')}){unconfirmed(h)}")
    else:
        lines.append("- Hiring: none found")
    if rs:
        lines.append(f"- Reviews: {len(rs)} source(s)")
        for r in rs[:5]:
            comp = r.get("complaints") or []
            lines.append(f"  - [{r.get('title', 'review')}]({r.get('url', '')})" + (f" — complaints: {comp}" if comp else "") + unconfirmed(r))
    else:
        lines.append("- Reviews: none found")
    lines.append("")
    lines.append(f"_Snippet:_ {rec.get('snippet', '') or 'n/a'}")
    lines.append("")
    return "\n".join(lines)


def render_note(lead_id: str, rec: dict, body_old: str | None, existing: dict, now: str) -> str:
    fm = "\n".join(f"{k}: {v}" for k, v in owned_frontmatter(lead_id, rec, existing))
    company = rec.get("name") or lead_id
    evidence = build_evidence(rec)
    ev_block = f"{EV_START}\n```json\n{evidence}\n```\n{EV_END}"

    if body_old is None:
        research = research_body(rec)
        body = (
            f"# {company}\n\n"
            f"## Pitch\n\n{build_pitch(rec)}\n\n"
            f"## Evidence\n\n{ev_block}\n\n"
            f"{research}\n"
            f"## Notes\n\n"
            f"## Activity\n\n"
            f"- {now} | crm_sync | import | created from local-biz-cache (lead-scraper) | next: —\n"
        )
        return f"---\n{fm}\n---\n\n{body}"

    # existing note: replace ONLY the fenced evidence block; keep every other byte
    if EV_START in body_old and EV_END in body_old:
        a = body_old.index(EV_START)
        b = body_old.index(EV_END) + len(EV_END)
        new_body = body_old[:a] + ev_block + body_old[b:]
    else:
        # no fence yet (hand-made note): insert Evidence after Pitch heading, or append before Activity
        new_body = None
        if "## Evidence" in body_old:
            new_body = re.sub(r"(## Evidence\n)", r"\1\n" + ev_block.replace("\\", "\\\\") + "\n", body_old, count=1)
        if new_body is None:
            new_body = body_old.rstrip("\n") + f"\n\n## Evidence\n\n{ev_block}\n"
    return f"---\n{fm}\n---\n\n{new_body.lstrip(chr(10))}"


def append_activity(text: str, line: str) -> str:
    if text.endswith("\n"):
        return text + line + "\n"
    return text + "\n" + line + "\n"


def read_index(leads_dir: Path) -> dict[str, Path]:
    idx: dict[str, Path] = {}
    for p in sorted(leads_dir.glob("*.md")):
        try:
            fm, _ = parse_fm(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        lid = fm.get("lead_id")
        if lid and lid not in idx:
            idx[lid] = p
    return idx


def atomic_write(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".crm-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def verify_write(path: Path, before: str | None, after_expected: str) -> bool:
    got = path.read_text(encoding="utf-8")
    if got != after_expected:
        return False
    if before is not None:
        # every non-owned frontmatter key must be byte-identical to what it was
        fm_b, body_b = parse_fm(before)
        fm_a, body_a = parse_fm(got)
        for k, v in fm_b.items():
            if k in OWNED:
                continue
            if fm_a.get(k) != v:
                return False
        # activity lines kept
        if body_b.count("\n- ") > 0:
            old_lines = [l for l in body_b.splitlines() if l.startswith("- ")]
            new_lines = [l for l in body_a.splitlines() if l.startswith("- ")]
            if any(l not in new_lines for l in old_lines):
                return False
    return True


# ── main ────────────────────────────────────────────────────────────────
def main() -> int:
    ap = argparse.ArgumentParser(description="Sync lead-scraper cache -> Obsidian NWP CRM notes")
    ap.add_argument("--vault", help="vault root (default: ~/.hermes/obsidian_vault)")
    ap.add_argument("--cache", help="cache json path")
    ap.add_argument("--tiers", default="Warm,Hot", help="comma-separated tiers to import")
    ap.add_argument("--min-mtime-guard", type=int, default=90, help="skip notes modified in last N seconds")
    ap.add_argument("--force", action="store_true", help="ignore the mtime guard")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not gate_ok():
        log("gate closed (crm-gate.json) — skipping")
        return 0

    vault = vault_root(args.vault)
    leads_dir = vault / LEADS_REL
    if not (vault / ".obsidian").exists() or not (vault / "20 - Projects").exists():
        log(f"ERROR: {vault} does not look like the Wonder vault (.obsidian / 20 - Projects missing)")
        return 2

    cache_path = Path(args.cache).expanduser() if args.cache else CACHE
    cache = json.loads(cache_path.read_text(encoding="utf-8"))
    businesses = cache.get("businesses") or {}

    tiers = {t.strip() for t in args.tiers.split(",") if t.strip()}
    selected = {
        lid: rec for lid, rec in businesses.items()
        if (rec.get("lead_score") or {}).get("tier") in tiers
        and rec.get("eligibility_state") == "eligible"
    }
    log(f"vault={vault}")
    log(f"cache={cache_path} (last_run={cache.get('last_run')}) businesses={len(businesses)} selected={len(selected)}")

    leads_dir.mkdir(parents=True, exist_ok=True)
    idx = read_index(leads_dir)
    log(f"existing lead notes indexed: {len(idx)}")

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    created = updated = unchanged = skipped_recent = 0
    errors: list[str] = []

    for lid, rec in sorted(selected.items()):
        try:
            path = idx.get(lid)
            if path is None:
                base = slug_name(rec.get("name") or lid, lid)
                path = leads_dir / f"{base}.md"
                if path.exists():
                    path = leads_dir / f"{base} ({lid}).md"
                new_text = render_note(lid, rec, None, {}, now)
                if not args.dry_run:
                    atomic_write(path, new_text)
                    if not verify_write(path, None, new_text):
                        errors.append(f"{path.name}: verify failed")
                created += 1
                idx[lid] = path
                continue

            before = path.read_text(encoding="utf-8")
            fm, body = parse_fm(before)
            if (not args.force) and (time.time() - path.stat().st_mtime) < args.min_mtime_guard:
                skipped_recent += 1
                continue
            new_text = render_note(lid, rec, body, fm, now)
            if new_text == before:
                unchanged += 1
                continue
            if not args.dry_run:
                atomic_write(path, new_text)
                if not verify_write(path, before, new_text):
                    errors.append(f"{path.name}: verify failed")
            updated += 1
        except Exception as e:  # noqa: BLE001
            errors.append(f"{lid}: {e}")

    total_notes = len(list(leads_dir.glob("*.md")))
    log(f"created={created} updated={updated} unchanged={unchanged} skipped_recent={skipped_recent} "
        f"errors={len(errors)} notes_in_folder={total_notes}")
    for e in errors[:10]:
        log(f"ERR {e}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
