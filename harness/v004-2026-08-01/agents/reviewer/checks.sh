#!/usr/bin/env bash
# reviewer가 냈다고 할 수 있는 조건.
# 리뷰를 돌렸는지가 아니라 **무엇이 남았는지가 숫자로 적혔는지**를 봅니다.
# 그 숫자가 병합 게이트의 입력입니다.
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/assert.sh"

issue="${1:?이슈키가 필요합니다}"
d=$(issue_dir "$issue")
[ -n "$d" ] || { bad "이슈 폴더가 없습니다: docs/issues/$issue-*"; done_; exit; }
rv="$d/review.md"

have_file "$rv" "review.md"
[ -f "$rv" ] || { done_; exit; }

at_least "$rv" '^## 회차 [0-9]+' 1 "회차"
at_least "$rv" '^- \*\*남은 P1·P2\*\*: *[0-9]+건' 1 "숫자로 적힌 남은 P1·P2"

ledger="$(git rev-parse --show-toplevel)/harness/findings-ledger.md"
grep -q "$issue" "$ledger" 2>/dev/null &&
  ok "원장에 $issue 행 있음" || bad "원장에 $issue 행이 없습니다"
done_
