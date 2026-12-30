#!/usr/bin/env python3
"""NWP CRM sync: local-biz-cache.json -> Obsidian lead notes (one note per lead).

Ownership:
  importer owns: type, lead_id, company, domain, trade, source, phone, email,
                 website, city, fit, why_now, need, size_proof, missing, score, tier,
                 eligibility, pitch, scraped_at, last_seen, sherlock_verdict
                 + the fenced Brief and Evidence blocks.
  Steven owns:   my_call, my_note, stage, owner, next_action, next_action_date,
                 last_contact, and every property not named here
  Ari owns:      ari_status
  shared:        ## Activity (append-only, EOF)

Rules: dedupe by lead_id, never rename a note, never overwrite non-owned keys or
prose (checked BEFORE writing), write only when bytes change, atomic replace.
New notes are created only for leads the pipeline marks fit "Retainer". Notes that
already exist are kept current whatever happens to the lead.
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


OWNED = [
    "type", "lead_id", "company", "domain", "trade", "source", "phone", "email",
    "website", "city", "fit", "why_now", "need", "size_proof", "missing", "score", "tier",
    "eligibility", "pitch", "scraped_at", "last_seen", "sherlock_verdict",
]
NEW_DEFAULTS = {          # added when missing, never changed afterwards
    "my_call": "",        # Yes | Small | No: beats the scraper in every view
    "my_note": "",
    "stage": "New",
    "owner": "Steven",
    "next_action": "",
    "next_action_date": "",
    "last_contact": "",
    "ari_status": "not_contacted",
}

EV_START = "<!-- nwp:evidence:start -->"
EV_END = "<!-- nwp:evidence:end -->"
BR_START = "<!-- nwp:brief:start -->"
BR_END = "<!-- nwp:brief:end -->"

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


def fit_of(rec: dict) -> dict:
    """The pipeline's retainer_fit, or an honest blank for a cache without it."""
    return rec.get("retainer_fit") or {"verdict": "Unproven", "missing": "not assessed yet"}


def build_pitch(rec: dict) -> str:
    """One line, from evidence only. No reason now means no pitch, just the question."""
    fit = fit_of(rec)
    if fit.get("why_now"):
        return f"{fit['why_now']}. Likely need: {fit.get('need', '')}"
    return fit.get("need") or "Unknown"


def md(text) -> str:
    """Web text made safe for one line of a note."""
    return re.sub(r"\s+", " ", str(text or "")).replace("[", "(").replace("]", ")").replace("<", "&lt;").strip()


def unconfirmed(row: dict) -> str:
    """Search rows the engine could not tie to this business are shown, labelled."""
    match = row.get("entity_match")
    return "" if match in (None, "strong") else " _(not confirmed as this business)_"


def build_evidence(rec: dict) -> str:
    sq = rec.get("site_quality")
    if isinstance(sq, dict) and "text_gz" in sq:     # compressed page text: unreadable in a note
        rec = {**rec, "site_quality": {k: v for k, v in sq.items() if k != "text_gz"}}
    return json.dumps(rec, indent=2, sort_keys=True, ensure_ascii=False, default=str)


def owned_values(lead_id: str, rec: dict) -> dict:
    ls = rec.get("lead_score") or {}
    sq = rec.get("site_quality") or {}
    fit = fit_of(rec)
    domain = first(rec.get("own_domains")) or first(rec.get("dir_domains")) or (rec.get("url") or "")
    website = f"https://{domain}" if domain and not str(domain).startswith("http") else str(domain)
    return {
        "type": "lead",
        "lead_id": lead_id,
        "company": rec.get("name") or lead_id,
        "domain": domain,
        "trade": rec.get("trade") or "",
        "source": "lead-scraper",
        "phone": first(rec.get("phones")) or first(sq.get("phones")),
        "email": first(rec.get("emails")) or first(sq.get("emails")),
        "website": website,
        "city": sq.get("city") or "",
        "fit": fit.get("verdict", ""),
        "why_now": fit.get("why_now", ""),
        "need": fit.get("need", ""),
        "size_proof": fit.get("size", ""),
        "missing": fit.get("missing", ""),
        "score": ls.get("score", ""),
        "tier": ls.get("tier") or "",
        "eligibility": rec.get("eligibility_state") or "",
        "pitch": build_pitch(rec),
        "scraped_at": (rec.get("first_seen") or "")[:10],
        "last_seen": (rec.get("last_seen") or "")[:10],
        "sherlock_verdict": rec.get("eligibility_state") or "",
    }


def split_fm(text: str) -> tuple[list[tuple[str, str]], str]:
    """Frontmatter as [(key, raw lines)] plus the body. A list or folded value
    stays attached to its key, so whatever Obsidian wrote is carried verbatim."""
    end = text.find("\n---\n", 4) if text.startswith("---\n") else -1
    if end == -1:
        return [], text
    blocks: list[tuple[str, str]] = []
    for line in text[4:end].split("\n"):
        m = re.match(r"([^\s:#-][^:]*):(?=\s|$)", line)
        if m:
            blocks.append((m.group(1).strip(), line))
        elif blocks:
            blocks[-1] = (blocks[-1][0], blocks[-1][1] + "\n" + line)
        else:
            blocks.append(("", line))
    return blocks, text[end + 5:]


def merge_fm(blocks: list[tuple[str, str]], values: dict) -> str:
    """Refresh the importer's keys in place, add missing ones, keep all others."""
    out, seen = [], set()
    for key, raw in blocks:
        seen.add(key)
        out.append(f"{key}: {yq(values[key])}" if key in values else raw)
    out += [f"{k}: {yq(v)}" for k, v in {**values, **NEW_DEFAULTS}.items() if k not in seen]
    return "\n".join(out)


HEADLINES = {
    "Retainer": "[!success] Call list: a reason now and proof of size",
    "Unproven": "[!question] Not proven yet",
    "No": "[!failure] Not a retainer prospect",
}


def build_brief(rec: dict) -> str:
    """The readable part of the note. Rebuilt on every sync."""
    fit, sq, ls = fit_of(rec), rec.get("site_quality") or {}, rec.get("lead_score") or {}
    v = owned_values("", rec)
    lines = [f"> {HEADLINES.get(fit.get('verdict'), HEADLINES['Unproven'])}",
             f"> **Why now:** {md(fit.get('why_now')) or 'nothing found'}"
             + (f" ([source]({fit['url']}))" if fit.get("url") else ""),
             f"> **Likely need:** {md(fit.get('need'))}",
             f"> **Size:** {md(fit.get('size')) or 'not proven'}"]
    if fit.get("missing"):
        lines.append(f"> **Missing:** {md(fit['missing'])}")
    contact = " · ".join(x for x in (v["phone"], v["email"], v["website"]) if x)
    lines += ["", f"**Contact:** {contact or 'none found'}",
              f"**Trade:** {v['trade']}" + (f" · **City:** {md(v['city'])}" if v["city"] else ""), "",
              "### What the scraper saw", "",
              f"- Score {ls.get('score', '')} ({ls.get('tier', '')}). Fit decides the list, the score only sorts it."]
    lines += [f"- {md(r)}" for r in ls.get("reasons") or []]
    tools = (sq.get("has_platform") or []) + (sq.get("has_crm") or []) + (sq.get("has_booking_system") or [])
    if tools:
        lines.append(f"- Already uses: {', '.join(map(md, tools))}")
    if sq.get("observed_at"):
        lines.append(f"- Site last read {sq['observed_at'][:10]}")
    for label, key in (("Hiring", "hiring_signals"), ("Reviews", "review_signals")):
        for r in list({r.get("url"): r for r in reversed(rec.get(key) or [])}.values())[::-1][:5]:
            comp = f": complaints {', '.join(map(md, r['complaints']))}" if r.get("complaints") else ""
            lines.append(f"- {label}: [{md(r.get('title')) or 'link'}]({r.get('url', '')}){comp}{unconfirmed(r)}")
    return f"{BR_START}\n" + "\n".join(lines) + f"\n{BR_END}"


# Every line the old importer wrote under "## Research". A section holding any
# other line was edited by a person and is left alone.
_OLD_RESEARCH = re.compile(
    r"\s*$|### (?:Sherlock verdict|Site|Signals)$|- (?:Verdict|Score|Why|Status|Automation gaps|Load signal"
    r"|Runs on|Detected|Hiring|Reviews): |- \*\*Low-score flag:|  - \[|_Snippet:_ ")


def drop_old_sections(body: str) -> str:
    """Remove the importer's old, never-refreshed Pitch and Research sections."""
    parts = re.split(r"(?m)^(?=## )", body)
    keep = []
    for part in parts:
        title, _, rest = part.partition("\n")
        rest_lines = [l for l in rest.split("\n") if l.strip()]
        old_pitch = title == "## Pitch" and len(rest_lines) == 1 and " \u2014 " in rest_lines[0]
        old_research = title == "## Research" and all(_OLD_RESEARCH.match(l) for l in rest_lines)
        if not (old_pitch or old_research):
            keep.append(part)
    return "".join(keep)


def swap_block(body: str, start: str, end: str, block: str) -> str | None:
    if start in body and end in body[body.index(start):]:
        a = body.index(start)
        return body[:a] + block + body[body.index(end, a) + len(end):]
    return None


def human_text(body: str) -> str:
    """What people wrote: the body without the importer's blocks and old sections."""
    for start, end in ((BR_START, BR_END), (EV_START, EV_END)):
        body = swap_block(body, start, end, "") or body
    body = drop_old_sections(body)
    return re.sub(r"\s+", " ", re.sub(r"(?m)^## Evidence\s*$", "", body)).strip()


def render_note(lead_id: str, rec: dict, before: str | None, now: str) -> str:
    values = owned_values(lead_id, rec)
    brief = build_brief(rec)
    evidence = f"{EV_START}\n```json\n{build_evidence(rec)}\n```\n{EV_END}"
    if before is None:
        return (f"---\n{merge_fm([], values)}\n---\n\n# {md(values['company'])}\n\n{brief}\n\n## Notes\n\n"
                f"## Evidence\n\n{evidence}\n\n## Activity\n\n"
                f"- {now} | crm_sync | import | created from local-biz-cache (lead-scraper) | next: \u2014\n")
    blocks, body = split_fm(before)
    # evidence first, so its JSON can never be mistaken for a heading or a fence
    new = swap_block(body, EV_START, EV_END, "\0EV\0")
    if new is None:
        new = body.rstrip("\n") + "\n\n## Evidence\n\n\0EV\0\n"
    with_brief = swap_block(new, BR_START, BR_END, "\0BR\0")
    if with_brief is None:
        new = drop_old_sections(new)
        with_brief, n = re.subn(r"(?m)\A(\s*# [^\n]*\n)", "\\1\n\0BR\0\n", new, count=1)
        if not n:
            with_brief = "\0BR\0\n\n" + new.lstrip("\n")
    new = with_brief.replace("\0BR\0", brief).replace("\0EV\0", evidence)
    return f"---\n{merge_fm(blocks, values)}\n---\n{new}"


def mark_stale(before: str) -> str:
    """The scraper no longer holds this lead: say so, touch nothing else."""
    blocks, body = split_fm(before)
    stale = {"fit": "Stale", "missing": "the scraper no longer finds this business"}
    return f"---\n{merge_fm(blocks, stale)}\n---\n{body}"


def lost_human_content(before: str, after: str) -> str:
    """"" when every property and every word a person owns survived, else what did not."""
    old, old_body = split_fm(before)
    new, new_body = split_fm(after)
    new = dict(new)
    for key, raw in old:
        if key not in OWNED and new.get(key) != raw:
            return f"property {key!r}"
    return "" if human_text(old_body) == human_text(new_body) else "text in the note"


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


# ── main ────────────────────────────────────────────────────────────────
def main() -> int:
    ap = argparse.ArgumentParser(description="Sync lead-scraper cache -> Obsidian NWP CRM notes")
    ap.add_argument("--vault", help="vault root (default: ~/.hermes/obsidian_vault)")
    ap.add_argument("--cache", help="cache json path")
    ap.add_argument("--tiers", default="", help="also create notes for these tiers, e.g. Warm,Hot (the old rule)")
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
        if rec.get("eligibility_state") == "eligible"
        and (fit_of(rec)["verdict"] == "Retainer" or (rec.get("lead_score") or {}).get("tier") in tiers)
    }
    log(f"vault={vault}")
    log(f"cache={cache_path} (last_run={cache.get('last_run')}) businesses={len(businesses)} selected={len(selected)}")

    leads_dir.mkdir(parents=True, exist_ok=True)
    idx = read_index(leads_dir)
    log(f"existing lead notes indexed: {len(idx)}")

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    created = updated = unchanged = skipped_recent = stale = 0
    errors: list[str] = []

    def write(path: Path, before: str | None, text: str) -> bool:
        lost = lost_human_content(before, text) if before is not None else ""
        if lost:
            errors.append(f"{path.name}: NOT written, would have lost {lost}")
            return False
        if not args.dry_run:
            atomic_write(path, text)
            if path.read_text(encoding="utf-8") != text:
                errors.append(f"{path.name}: read back differently")
        return True

    # a half-empty cache must not brand the whole vault stale
    found = sum(lid in businesses for lid in idx)
    may_stale = found * 2 >= len(idx)
    for lid in sorted({*selected, *idx}):
        try:
            rec, path = businesses.get(lid), idx.get(lid)
            if path is None:
                base = slug_name(rec.get("name") or lid, lid)
                path = leads_dir / f"{base}.md"
                if path.exists():
                    path = leads_dir / f"{base} ({lid}).md"
                created += write(path, None, render_note(lid, rec, None, now))
                continue
            if rec is None and not may_stale:
                continue
            before = path.read_text(encoding="utf-8")
            if (not args.force) and (time.time() - path.stat().st_mtime) < args.min_mtime_guard:
                skipped_recent += 1
                continue
            text = render_note(lid, rec, before, now) if rec is not None else mark_stale(before)
            if text == before:
                unchanged += 1
            elif write(path, before, text):
                updated += 1
                stale += rec is None
        except Exception as e:  # noqa: BLE001
            errors.append(f"{lid}: {e}")

    total_notes = len(list(leads_dir.glob("*.md")))
    log(f"created={created} updated={updated} unchanged={unchanged} stale={stale} skipped_recent={skipped_recent} "
        f"errors={len(errors)} notes_in_folder={total_notes}")
    for e in errors[:10]:
        log(f"ERR {e}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
