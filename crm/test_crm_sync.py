#!/usr/bin/env python3
"""Offline checks for crm_sync.py, in a throwaway vault. Run: python3 crm/test_crm_sync.py"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SYNC = Path(__file__).with_name("crm_sync.py")
FIT = {"verdict": "Retainer", "why_now": "Job page open for: Bookkeeper", "need": "billing and bookkeeping",
       "url": "https://a.com/jobs", "size": "12 trucks", "missing": ""}
OLD_NOTE = """---
type: lead
lead_id: old
company: Old Name
score: 62
tier: Warm
stage: Contacted
my_note: know the owners
next_action_date: 2026-12-31
tags:
  - norco
  - "horse: town"
---

# Old Name

## Pitch

Fencing \u2014 no booking system, no CRM

## Evidence

<!-- nwp:evidence:start -->
```json
{"note": "## Research"}
```
<!-- nwp:evidence:end -->

## Research

### Sherlock verdict

- Verdict: **eligible** \u2014 fine
- Score: **62** (Warm)

## Notes

Met them at the feed store.

## Activity

- 2026-12-17 | crm_sync | import
- 2026-12-20 | me | called, left voicemail
"""


def biz(**kw):
    return {"name": "Acme Fence", "trade": "Fencing", "phones": ["(951) 225-1131"], "own_domains": ["a.com"],
            "eligibility_state": "eligible", "lead_score": {"score": 34, "tier": "Cold", "reasons": ["r1"]},
            "retainer_fit": FIT, **kw}


def main():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / ".obsidian").mkdir()
        leads = root / "20 - Projects/23 - North Pro Projects/Leads"
        leads.mkdir(parents=True)
        cache = root / "cache.json"

        def sync(businesses, *args):
            cache.write_text(json.dumps({"businesses": businesses}))
            r = subprocess.run([sys.executable, str(SYNC), "--vault", td, "--cache", str(cache), "--force", *args],
                               capture_output=True, text=True, env={**os.environ, "HOME": td})
            assert r.returncode == 0, r.stdout + r.stderr
            return r.stdout

        no = {**FIT, "verdict": "Unproven", "why_now": "", "missing": "a reason now"}
        old = leads / "Old Name.md"
        old.write_text(OLD_NOTE)
        # a person rewrote this Research section: it must survive
        mine = OLD_NOTE.replace("lead_id: old", "lead_id: mine").replace("- Verdict:", "Steven: great fit\n- Verdict:")
        (leads / "Mine.md").write_text(mine)
        world = {"old": biz(retainer_fit=no), "mine": biz(retainer_fit=no), "new": biz(name="New Co"),
                 "weak": biz(name="Weak Co", retainer_fit=no, lead_score={"score": 60, "tier": "Warm"})}
        out = sync(world, "--dry-run")
        assert old.read_text() == OLD_NOTE and "created=1 updated=2" in out, out
        sync(world)
        t = old.read_text()
        for kept in ("stage: Contacted", "my_note: know the owners", 'tags:\n  - norco\n  - "horse: town"',
                     "next_action_date: 2026-12-31", "Met them at the feed store.", "called, left voicemail"):
            assert t.count(kept) == 1, f"lost or doubled: {kept}"
        assert "tier: Cold" in t and "score: 34" in t and "fit: Unproven" in t, "a dropped lead must be refreshed"
        assert "no CRM" not in t and "## Research" not in t, "stale pitch and research must go"
        assert 'my_call: ""' in t, "the field for the owner's own verdict is added"
        assert "Steven: great fit" in (leads / "Mine.md").read_text()
        assert (leads / "New Co.md").exists() and not (leads / "Weak Co.md").exists(), "only retainer fits get notes"
        assert "updated=0 unchanged=3" in sync(world), "a second run must change nothing"

        # the owner's edits survive the next change
        old.write_text(t.replace('my_call: ""', "my_call: Small").replace("feed store.", "feed store twice."))
        world["old"]["lead_score"]["score"] = 35
        sync(world)
        t = old.read_text()
        assert "my_call: Small" in t and "feed store twice." in t and "score: 35" in t

        # gone from the scraper: marked, not deleted; an empty cache marks nothing
        del world["old"]
        sync(world)
        assert "fit: Stale" in old.read_text() and "my_call: Small" in old.read_text()
        sync({})
        assert "fit: Retainer" in (leads / "New Co.md").read_text(), "an empty cache branded notes stale"
        assert "created=1" in sync(world, "--tiers", "Warm,Hot"), "--tiers brings the old rule back"
    print("crm_sync checks: all passed")


if __name__ == "__main__":
    main()
