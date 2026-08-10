#!/usr/bin/env bash
# 이 설계로 구현해도 되나. 사람이 봐야 하는 유일한 자리입니다.
#
# APP-263은 여기서 사람이 계획을 이해하지 못한 채 승인했고 결과가 목표와 달랐습니다.
# 그래서 물음에 숫자를 실어 보냅니다. "괜찮아 보이나요"는 판정이 못 됩니다.
#
# 무인이면 `judge` 가 `approver` 를 대신 세웁니다. 판단은 원장에 남습니다.
source "$FLOW_LIB"
d=$(ls -d "$PWD"/docs/issues/"$FLOW_ISSUE"-* 2>/dev/null | head -1)
[ -n "$d" ] || { flow_log "이슈 폴더가 없습니다"; exit 1; }
[ -f "$d/plan.md" ] || { flow_log "계획이 안 섰습니다"; exit 1; }

# **무엇을 맡았는지와 무엇을 설계했는지를 나란히 놓습니다.** APP-320 은 이슈와
# 무관한 설계가 형식 검사를 만점으로 통과했습니다. 주제가 어긋난 것은 세어서
# 못 잡고 두 제목을 나란히 놓으면 한눈에 보입니다
asked=$(flow_issue_title "$FLOW_WORK/issue.md")
[ -n "$asked" ] || { flow_log "이슈 본문이 없어 무엇을 맡았는지 대조할 수 없습니다"; exit 1; }
made=$(sed -n '1s/^# *//p' "$d/plan.md" 2>/dev/null)

# 무엇을 왜 하는지는 `ideate` 가 정해서 여기 남깁니다. 없으면 `planner` 가 혼자
# 판단한 것이라 사람이 한 번 더 봐야 합니다
why=$(ls "$PWD"/docs/ideation/"$FLOW_ISSUE"-*.md 2>/dev/null | head -1)
[ -n "$why" ] || flow_log "docs/ideation/ 에 이력이 없습니다. planner 가 혼자 정했습니다"

# 되돌리기에 예산을 둡니다. 없으면 설계가 계속 얕을 때 무한히 돕니다
budget=2
n=$(cat "$FLOW_WORK/plan-rounds" 2>/dev/null || echo 0)

# **되돌릴 때는 왜 되돌리는지를 실어 보냅니다.** 안 실으면 `planner` 는 같은 이슈와
# 이미 나와 있는 `plan.md` 를 다시 받고, 그것을 "이미 된 것"으로 읽어 그대로 둡니다.
# 되돌리기 예산만 타고 계획은 안 바뀝니다.
#
# 그래서 답을 선택지로 가두지 않습니다. **승인이 아닌 것은 전부 되돌리기**이고,
# 고칠 곳을 적어 답하면 그 문장이 `10-plan` 의 작업 설명으로 갑니다.
_hand_back() {
  [ "$1" = "다시 설계" ] && { rm -f "$FLOW_WORK/plan-feedback.md"; return 0; }
  {
    printf '%s\n\n' "위에 실린 계획은 아래 이유로 거절됐습니다. **다시 조사하지 말고 그 자리를 고쳐서 다시 쓰세요.**"
    printf '%s\n' "$1"
  } > "$FLOW_WORK/plan-feedback.md"
}

case "$FLOW_ANSWER" in
  # 이 회차의 첫 판정입니다. **지난 회차의 지적을 여기서 걷습니다** — `$FLOW_WORK` 는
  # 워크플로 이름으로 잡혀서 다음 이슈가 같은 자리를 씁니다. 안 걷으면 남의 지적이
  # 그 이슈의 첫 설계로 갑니다
  "") rm -f "$FLOW_WORK/plan-feedback.md" ;;
  # **회차 수도 같이 걷습니다.** 지우는 자리가 없어서 한 번 되돌리면 그 값이 남고,
  # 다음 이슈가 예산을 물려받아 되돌리기 없이 막힙니다
  승인) rm -f "$FLOW_WORK/plan-rounds"; exit 0 ;;
  *)
    if [ "$n" -ge "$budget" ]; then
      rm -f "$FLOW_WORK/plan-rounds"
      flow_log "되돌리기 예산 ${budget}회를 다 썼습니다. 사람이 봐야 합니다"
      exit 1
    fi
    printf '%s' "$((n + 1))" > "$FLOW_WORK/plan-rounds"
    _hand_back "$FLOW_ANSWER"
    flow_goto 10-plan
    exit 0 ;;
esac

flow_gate "맡은 것: ${asked} / 계획한 것: ${made:-(제목 없음)}. 이력 ${why:+있음}${why:-없음} · 되돌리기 ${n}/${budget}회. 이 계획으로 구현할까요? (고칠 곳을 적어 답하면 그대로 planner 에게 갑니다)" \
  "승인" "다시 설계"
