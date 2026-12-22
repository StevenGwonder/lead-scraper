#!/usr/bin/env python3
"""Build a blind labeling sheet: would you call this business?

    python3 scripts/make-label-sheet.py --cache ~/.hermes/scripts/local-biz-cache.json --out /tmp/label-sheet.html

Samples 40 in-area businesses (20 Warm, 10 just below Warm at 30-39, 10 the engine
could not read) and shuffles them. The page never shows a score, tier, reason or
pitch, so the labels measure the engine instead of echoing it. Its button downloads
{key: {"label": "good_fit"|"possible_fit"|"bad_fit", "reason": ..., "labeled_by": ...}}
with the same keys as the cache. The cache is only read.
"""
import argparse
import html
import importlib.util
import json
import random
import re
import sys
import tempfile
from pathlib import Path

STRATA = (("Warm", 20), ("scored 30-39", 10), ("blocked, frozen or unread", 10))
CHOICES = (("good_fit", "Would call"), ("possible_fit", "Maybe"), ("bad_fit", "No"))


def load_pipeline():
    path = Path(__file__).resolve().parent.parent / "local-biz-92562.py"
    spec = importlib.util.spec_from_file_location("pipeline", path)
    pipe = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(pipe)
    return pipe


def stratum(pipe, biz):
    """Index into STRATA, or None when the record should not be labeled."""
    if biz.get("_retired") or biz.get("directory_record") or not biz.get("name"):
        return None
    if not (biz.get("own_domains") or biz.get("phones")):
        return None                         # nothing to judge it by
    state = biz.get("eligibility_state")
    sq = biz.get("site_quality") or {}
    if state == "rejected" or pipe.geo_verdict(biz.get("phones"), biz.get("own_domains"),
                                               "", sq) == "out_of_area":
        return None
    score = biz.get("lead_score") or {}
    if sq.get("status") != "up" or biz.get("directory_cleared_at"):
        return 2
    if state != "eligible":
        return None
    if score.get("tier") in ("Warm", "Hot"):
        return 0
    return 1 if 30 <= (score.get("score") or 0) <= 39 else None


def pick(pipe, businesses, rng):
    pools = [[] for _ in STRATA]
    for key, biz in sorted(businesses.items()):
        s = stratum(pipe, biz)
        if s is not None:
            pools[s].append((key, biz))
    chosen = []
    for (label, want), pool in zip(STRATA, pools):
        take = rng.sample(pool, min(want, len(pool)))
        print(f"{label}: {len(take)} of {len(pool)}", file=sys.stderr)
        chosen += take
    rng.shuffle(chosen)
    return chosen


def card(pipe, n, key, biz):
    esc = lambda v: html.escape(str(v), quote=True)  # noqa: E731
    sq = biz.get("site_quality") or {}
    domain = re.sub(r"[^\w.-]", "", (biz.get("own_domains") or [""])[0])
    site = (f'<a href="https://{esc(domain)}" target="_blank" rel="noopener noreferrer">{esc(domain)}</a>'
            if domain else "no website known")
    status = {"up": "opened", "blocked": "blocked our reader", "down": "looked dead",
              "unknown": "could not be read"}.get(sq.get("status"), "not opened yet")
    read = (sq.get("observed_at") or "")[:10]
    place = sq.get("address") or ", ".join(p for p in (sq.get("city"), sq.get("state")) if p) or "address not seen"
    facts = (("Trade", esc(biz.get("trade") or "unknown")), ("Website", site),
             ("Phone", esc(", ".join((biz.get("phones") or [])[:2]) or "none found")), ("Where", esc(place)),
             ("Site check", esc(status + (f", {read}" if read else ""))),
             ("Review pages found", str(len(pipe._strong_rows(biz, "review_signals")))))
    rows = "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in facts)
    radios = "".join(f'<label><input type="radio" name="c{n}" value="{v}"> {t}</label>' for v, t in CHOICES)
    return (f'<fieldset data-key="{esc(key)}"><legend>{n}. {esc(biz["name"])}</legend><dl>{rows}</dl>'
            f'<div class="pick">{radios}</div>'
            f'<input type="text" class="note" placeholder="Why? (optional)" aria-label="Note for {esc(biz["name"])}">'
            "</fieldset>")


PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Would you call them?</title>
<style>
body{font:16px/1.45 system-ui,sans-serif;max-width:720px;margin:0 auto;padding:16px 16px 96px;color:#1d1d1f;background:#fafafa}
fieldset{border:1px solid #ccc;border-radius:8px;background:#fff;margin:0 0 16px;padding:12px 16px}
fieldset.done{border-color:#2e7d32}legend{font-weight:600;padding:0 6px}
dl{display:grid;grid-template-columns:auto 1fr;gap:2px 14px;margin:0 0 10px}dt{color:#666}dd{margin:0;overflow-wrap:anywhere}
.pick label{display:inline-block;padding:8px 14px 8px 0;cursor:pointer}.note{width:100%;box-sizing:border-box;padding:8px;font:inherit}
footer{position:fixed;inset:auto 0 0;background:#fff;border-top:1px solid #ccc;padding:12px 16px;display:flex;gap:16px;align-items:center;justify-content:center}
button{font:inherit;font-weight:600;padding:10px 18px;border:0;border-radius:6px;background:#1d4ed8;color:#fff;cursor:pointer}
</style>
<h1>Would you call them?</h1>
<p>Look at each business the way you would before picking up the phone. Your answers are kept in this browser until you download them.</p>
@@CARDS@@
<footer><span id="count"></span><button id="save">Download labels</button></footer>
<script>
const store = "labels-@@SHEET@@", by = @@BY@@, cards = [...document.querySelectorAll("fieldset")];
let saved = {}; try { saved = JSON.parse(localStorage.getItem(store)) || {}; } catch (e) {}
const read = () => Object.fromEntries(cards.map(c => [c.dataset.key, {
  label: (c.querySelector("input:checked") || {}).value || "", reason: c.querySelector(".note").value.trim(), labeled_by: by}]));
function update() {
  const all = read(); let n = 0;
  for (const c of cards) { const d = !!all[c.dataset.key].label; c.classList.toggle("done", d); n += d; }
  document.getElementById("count").textContent = n + " of " + cards.length + " labeled";
  try { localStorage.setItem(store, JSON.stringify(all)); } catch (e) {}
}
for (const c of cards) {
  const s = saved[c.dataset.key]; if (!s) continue;
  c.querySelector(".note").value = s.reason || "";
  for (const r of c.querySelectorAll("input[type=radio]")) r.checked = r.value === s.label;
}
document.addEventListener("input", update); update();
document.getElementById("save").onclick = () => {
  const out = Object.fromEntries(Object.entries(read()).filter(([, v]) => v.label));
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(out, null, 2)], {type: "application/json"}));
  a.download = store + ".json"; a.click(); URL.revokeObjectURL(a.href);
};
</script></html>
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cache", required=True, type=Path, help="local-biz cache JSON (read only)")
    ap.add_argument("--out", required=True, type=Path, help="HTML file to write")
    ap.add_argument("--seed", type=int, help="repeat an earlier sample")
    ap.add_argument("--labeled-by", default="steven")
    args = ap.parse_args()
    if args.out.resolve() == args.cache.resolve():
        ap.error("--out would overwrite the cache")
    pipe = load_pipeline()
    # Work on a private copy: load_cache() applies the current rules in memory and
    # must have no way to touch the real cache or reports directory.
    with tempfile.TemporaryDirectory() as td:
        pipe.CACHE_FILE, pipe.REPORT_DIR = Path(td) / "cache.json", Path(td) / "reports"
        pipe.CACHE_FILE.write_bytes(args.cache.read_bytes())
        businesses = pipe.load_cache()["businesses"]
    seed = args.seed if args.seed is not None else random.randrange(10 ** 6)
    chosen = pick(pipe, businesses, random.Random(seed))
    page = PAGE.replace("@@SHEET@@", str(seed)).replace("@@BY@@", json.dumps(args.labeled_by).replace("<", "\\u003c"))
    page = page.replace("@@CARDS@@", "\n".join(card(pipe, n, k, b) for n, (k, b) in enumerate(chosen, 1)))
    args.out.write_text(page, encoding="utf-8")
    print(f"{len(chosen)} businesses -> {args.out} (seed {seed})")


if __name__ == "__main__":
    main()
