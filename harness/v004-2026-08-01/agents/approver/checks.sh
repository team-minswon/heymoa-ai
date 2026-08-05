#!/usr/bin/env bash
# approver가 냈다고 할 수 있는 조건.
# 답이 선택지 안에 있나만 봅니다. 옳은 판단인지는 여기서 안 봅니다.
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/assert.sh"

f="${FLOW_WORK:-.harness/runs/adhoc}/approver/answer.txt"
have_file "$f" "answer.txt"
[ -f "$f" ] || { done_; exit; }

ans=$(head -n1 "$f" | sed 's/^ *//; s/ *$//')
[ -n "$ans" ] && ok "답 「${ans}」" || { bad "답이 비었습니다"; done_; exit; }

# 선택지를 준 게이트면 그 안에 있어야 합니다. 밖의 답은 갈 곳이 없습니다
if [ -n "${FLOW_GATE_OPTIONS:-}" ]; then
  hit=0
  while IFS= read -r o || [ -n "$o" ]; do
    [ "$o" = "$ans" ] && { hit=1; break; }
  done < <(printf '%s' "$FLOW_GATE_OPTIONS" | tr '|' '\n')
  [ "$hit" = 1 ] && ok "선택지 안" ||
    bad "선택지 밖입니다. 하나를 글자 그대로 적어 주세요: ${FLOW_GATE_OPTIONS//|/, }"
fi
done_
