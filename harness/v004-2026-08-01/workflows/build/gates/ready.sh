#!/usr/bin/env bash
# 구현을 시작해도 되나. 계획 없이 코드를 쓰는 것을 막는 자리입니다.
#
# APP-263이 계획 없이 시작해서 목표와 다른 구조를 만들었고 APP-298이 되돌렸습니다.
# 여기는 사람을 안 부릅니다. 계획이 있으면 통과이고 없으면 막힘이라 판단이 필요 없습니다.
source "$WF_LIB"
d=$(ls -d "$PWD"/docs/issues/"$WF_ISSUE"-* 2>/dev/null | head -1)
[ -n "$d" ] || { wf_log "이슈 폴더가 없습니다. design 을 먼저 돌리세요"; exit 1; }

"$WF_AGENTS/designer/checks.sh" "$WF_ISSUE" >/dev/null 2>&1 || {
  wf_log "설계가 안 섰습니다. design 을 먼저 돌리세요"
  exit 1
}
wf_log "계획이 있습니다 — ${d#"$PWD"/}/plan.md"
