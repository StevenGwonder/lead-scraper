#!/usr/bin/env bash
# SGW-938 B6 — repository verification command.
# Runs: syntax check → scoring self-check → coverage report → offline benchmark.
# Exit non-zero on any failure. No crawl, no network. The live cache is read, never
# written; the coverage JSON goes to a temp dir that is removed on exit.
set -uo pipefail
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1
tmp="$(mktemp -d)" || exit 1
trap 'rm -rf "$tmp"' EXIT

echo "== [1/5] Syntax check =="
python3 -c "import ast; ast.parse(open('local-biz-92562.py').read()); print('  OK: local-biz-92562.py parses')" || exit 1

echo "== [2/5] Scoring + identity self-check =="
python3 local-biz-92562.py --self-check || exit 1

echo "== [3/5] Signal-coverage report (cache-only, no network) =="
python3 local-biz-92562.py --coverage --coverage-out "$tmp/coverage.json" || exit 1

echo "== [4/5] Offline benchmark (live pipeline vs labeled fixture) =="
python3 benchmark/evaluate.py --top 10 || exit 1

echo "== [5/5] Obsidian sync (throwaway vault) =="
python3 crm/test_crm_sync.py || exit 1

echo
echo "ALL CHECKS PASSED"
