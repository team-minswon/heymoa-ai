#!/usr/bin/env bash
# 조사와 공격이 끝났나. 설계를 시작해도 되는가를 판정합니다.
#
# 사람에게는 무엇을 못 봤는지를 보여 주고 갑니다. 조사가 얕은 채로 설계에 들어가면
# 없는 함정을 피하는 구조가 남습니다.
source "$WF_LIB"
d=$(ls -d "$PWD"/docs/issues/"$WF_ISSUE"-* 2>/dev/null | head -1)
[ -n "$d" ] || { wf_log "이슈 폴더가 없습니다"; exit 1; }

unknown=$(sed -n '/^## 확인 못 한 것/,/^## /p' "$d/spec.md" 2>/dev/null | grep -c '^- ')
tigers=$(grep -c '갈래\*\*: *호랑이' "$d/challenge.md" 2>/dev/null || true)

# 되돌리기에 예산을 둡니다. 없으면 조사가 계속 얕을 때 무한히 돕니다.
# 리뷰 회차가 3회인 것과 같은 이유입니다
budget=2
n=$(cat "$WF_WORK/survey-rounds" 2>/dev/null || echo 0)

case "$WF_ANSWER" in
  "") ;;
  진행) exit 0 ;;
  "다시 조사")
    printf '%s' "$((n + 1))" > "$WF_WORK/survey-rounds"
    wf_goto 10-survey
    exit 0 ;;
  "사람에게")
    wf_log "조사가 예산 안에 안 끝났습니다. 사람이 봐야 합니다"
    exit 1 ;;
  *) exit 1 ;;
esac

# 예산이 찼으면 못 지킬 선택지를 내밀지 않습니다. 물음 자체가 달라집니다
if [ "$n" -ge "$budget" ]; then
  wf_gate "조사를 ${budget}회 되돌렸는데 확인 못 한 것이 ${unknown}건 남았습니다. 이대로 설계할까요?" \
    "진행" "사람에게"
else
  wf_gate "확인 못 한 것 ${unknown}건, 호랑이 반박 ${tigers}건입니다 (되돌리기 ${n}/${budget}회). 설계로 갈까요?" \
    "진행" "다시 조사"
fi
