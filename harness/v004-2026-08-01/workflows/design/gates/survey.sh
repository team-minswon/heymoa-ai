#!/usr/bin/env bash
# 조사와 공격이 끝났나. 설계를 시작해도 되는가를 판정합니다.
#
# 사람에게는 무엇을 못 봤는지를 보여 주고 갑니다. 조사가 얕은 채로 설계에 들어가면
# 없는 함정을 피하는 구조가 남습니다.
source "$WF_LIB"
d=$(ls -d "$PWD"/docs/issues/"$WF_ISSUE"-* 2>/dev/null | head -1)
[ -n "$d" ] || { wf_log "이슈 폴더가 없습니다"; exit 1; }

unknown=$(sed -n '/^## 확인 못 한 것/,/^## /p' "$d/spec.md" 2>/dev/null | grep -c '^- ')
tigers=$(grep -c '갈래\*\*: *호랑이' "$d/challenge.md" 2>/dev/null || echo 0)

case "$WF_ANSWER" in
  "") ;;
  진행) exit 0 ;;
  "다시 조사") wf_goto 10-survey; exit 0 ;;
  *) exit 1 ;;
esac

if [ "${WF_MODE:-attended}" = unattended ]; then
  # 사람이 없으면 approver 가 답합니다. 못 본 것이 많으면 되돌립니다
  wf_gate "조사에 확인 못 한 것이 ${unknown}건, 호랑이 반박이 ${tigers}건입니다. 설계로 갈까요?" \
    "진행" "다시 조사"
  exit 0
fi
wf_gate "확인 못 한 것 ${unknown}건, 호랑이 반박 ${tigers}건. 설계로 갈까요?" \
  "진행" "다시 조사"
