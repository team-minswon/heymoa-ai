#!/usr/bin/env bash
# analyst가 냈다고 할 수 있는 조건. 숫자 없는 발견은 발견이 아닙니다.
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/assert.sh"

out="${FLOW_WORK:-.harness/runs/adhoc}/analyst/findings.md"
have_file "$out" "findings.md"
[ -f "$out" ] || { done_; exit; }

at_least "$out" '^### [0-9]+\.' 1 "발견"
at_least "$out" '^- \*\*숫자\*\*.*[0-9]' 1 "숫자를 댄 발견"
have_section "$out" "못 본 것"

# 시크릿이 새면 안 됩니다
if grep -qE '(sk-lf-|pk-lf-)[0-9a-f]{8}' "$out"; then
  bad "시크릿이 그대로 적혔습니다"
else
  ok "시크릿 안 샘"
fi
done_
