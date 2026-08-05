#!/usr/bin/env bash
# 이 설계로 구현해도 되나. 사람이 봐야 하는 유일한 자리입니다.
#
# APP-263은 여기서 사람이 계획을 이해하지 못한 채 승인했고 결과가 목표와 달랐습니다.
# 그래서 물음에 숫자를 실어 보냅니다. "괜찮아 보이나요"는 판정이 못 됩니다.
#
# 무인이면 `judge` 가 `approver` 를 대신 세웁니다. 판단은 원장에 남습니다.
source "$WF_LIB"
d=$(ls -d "$PWD"/docs/issues/"$WF_ISSUE"-* 2>/dev/null | head -1)
[ -n "$d" ] || { wf_log "이슈 폴더가 없습니다"; exit 1; }
[ -f "$d/spec.md" ] || { wf_log "spec.md 가 없습니다. wf ideate 로 무엇을 왜 할지부터 정하세요"; exit 1; }

# **무엇을 맡았는지와 무엇을 설계했는지를 나란히 놓습니다.** APP-320 은 이슈와
# 무관한 설계가 형식 검사를 만점으로 통과했습니다. 주제가 어긋난 것은 세어서
# 못 잡고 두 제목을 나란히 놓으면 한눈에 보입니다
asked=$(wf_issue_title "$WF_WORK/issue.md")
[ -n "$asked" ] || { wf_log "이슈 본문이 없어 무엇을 맡았는지 대조할 수 없습니다"; exit 1; }
made=$(sed -n '1s/^# *//p' "$d/spec.md" 2>/dev/null)

# 되돌리기에 예산을 둡니다. 없으면 설계가 계속 얕을 때 무한히 돕니다
budget=2
n=$(cat "$WF_WORK/plan-rounds" 2>/dev/null || echo 0)

case "$WF_ANSWER" in
  "") ;;
  승인) exit 0 ;;
  "다시 설계")
    if [ "$n" -ge "$budget" ]; then
      wf_log "되돌리기 예산 ${budget}회를 다 썼습니다. 사람이 봐야 합니다"
      exit 1
    fi
    printf '%s' "$((n + 1))" > "$WF_WORK/plan-rounds"
    wf_goto 10-plan
    exit 0 ;;
  *) exit 1 ;;
esac

wf_gate "맡은 것: ${asked} / 설계한 것: ${made:-(제목 없음)}. 되돌리기 ${n}/${budget}회입니다. 이 설계로 구현할까요?" \
  "승인" "다시 설계"
