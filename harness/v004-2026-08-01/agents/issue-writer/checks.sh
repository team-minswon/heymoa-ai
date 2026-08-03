#!/usr/bin/env bash
# issue-writer가 냈다고 할 수 있는 조건.
# 안 만들기로 한 것도 판단이라 흔적을 요구합니다.
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/assert.sh"

out="${WF_WORK:-.harness/runs/adhoc}/issue-writer/created.txt"
have_file "$out" "created.txt"
[ -f "$out" ] || { done_; exit; }

if grep -qE '^APP-[0-9]+' "$out"; then
  ok "만든 이슈 $(grep -cE '^APP-[0-9]+' "$out")건"
elif grep -qi '없음' "$out"; then
  ok "안 만들기로 했습니다"
else
  bad "이슈 키도 '없음'도 없습니다"
fi
done_
