#!/usr/bin/env bash
# Weekly owner-ready prospect brief (SGW-926) from cache; read-only, no crawl, no send.
set -uo pipefail
cd /home/steven/lead-scraper || exit 1
exec python3 local-biz-92562.py --weekly-brief
