#!/usr/bin/env bash
# Local-biz briefing generator; after it finishes, sync the lead cache into the
# Obsidian NWP CRM (20 - Projects/23 - North Pro Projects/Leads).
# crm_sync output goes to a log file so the Telegram delivery of this job is unchanged.
set -uo pipefail
cd /home/steven/lead-scraper || exit 1
mkdir -p /home/steven/.hermes/scripts/logs
rc=0
python3 local-biz-92562.py --html --backup || rc=$?
python3 /home/steven/.hermes/scripts/crm_sync.py >> /home/steven/.hermes/scripts/logs/crm_sync.log 2>&1 || true
exit "$rc"
