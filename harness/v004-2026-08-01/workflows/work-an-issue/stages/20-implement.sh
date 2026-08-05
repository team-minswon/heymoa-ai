#!/usr/bin/env bash
# flow:desc 구현하고 문서를 맞춘다
# flow:gate gates/plan.sh
# flow:retry 1
source "$FLOW_LIB"
# 설계가 산출물인 이슈는 여기서 끝납니다
d=$(ls -d "$PWD"/docs/issues/"$FLOW_ISSUE"-* 2>/dev/null | head -1)
[ -f "$d/plan.md" ] || {
  flow_log "계획이 없습니다. 설계로 끝나는 이슈입니다"
  flow_goto end
  exit 0
}
"$FLOW_AGENTS/implementer/run.sh" "$FLOW_ISSUE"
