#!/usr/bin/env bash
# 착수해도 되나. triager 가 쪼개거나 닫았으면 이 이슈로는 더 갈 수 없습니다.
source "$WF_LIB"
r="${WF_WORK:-.harness/runs/adhoc}/triager/report.md"
[ -f "$r" ] || exit 0   # 아직 안 돌았습니다

case "$WF_ANSWER" in
  "") ;;
  진행) exit 0 ;;
  중단) exit 1 ;;
  *) exit 1 ;;
esac

if grep -qE '(쪼갬|합침|닫음)' "$r"; then
  wf_gate "이 이슈가 쪼개지거나 합쳐졌습니다. 그래도 이대로 갈까요?" "중단" "진행"
  exit 0
fi
wf_log "이슈가 그대로입니다"
