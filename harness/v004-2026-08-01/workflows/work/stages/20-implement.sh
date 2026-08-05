#!/usr/bin/env bash
# wf:desc 구현하고 문서를 맞춘다
# wf:gate gates/plan.sh
# wf:retry 1
source "$WF_LIB"
# 설계가 산출물인 이슈는 여기서 끝납니다
d=$(ls -d "$PWD"/docs/issues/"$WF_ISSUE"-* 2>/dev/null | head -1)
[ -f "$d/plan.md" ] || {
  wf_log "계획이 없습니다. 설계로 끝나는 이슈입니다"
  wf_goto end
  exit 0
}
"$WF_AGENTS/implementer/run.sh" "$WF_ISSUE"
