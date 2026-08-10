#!/usr/bin/env bash
# flow:desc 사람과 설계를 정한다
# flow:actor main
#
# **이 단계는 서브에이전트를 안 부릅니다.** 무엇을 포기하고 어느 쪽 위험을 받을지는
# 사람이 있어야 정해지고, 러너가 대신 답할 수 없습니다. main 이 `writing-a-spec`
# skill 로 캐묻고 `spec.md` 를 남기면 그때 다음 단계가 갑니다.
#
# 전환은 `flow-ask` 가 합니다. 러너는 물음을 걸고 기다릴 뿐이라 이 단계 때문에
# 러너가 아는 것이 늘지 않습니다.
source "$FLOW_LIB"

d=$(ls -d "$PWD"/docs/issues/"$FLOW_ISSUE"-* 2>/dev/null | head -1)
[ -n "$d" ] || { flow_log "이슈 폴더가 없습니다"; exit 1; }

# 이미 있으면 그냥 지나갑니다. 다시 돌릴 때마다 사람을 부르면 판이 안 굴러갑니다
[ -f "$d/spec.md" ] && { flow_log "설계가 이미 있습니다 — ${d#"$PWD"/}/spec.md"; exit 0; }

# 사람이 캐묻는 시간이라 몇 분이 아니라 몇십 분입니다. `flow-ask` 의 기본 시한으로는
# 짧습니다
export FLOW_ASK_TIMEOUT="${FLOW_DESIGN_TIMEOUT:-3600}"

# **새 세션을 권합니다.** 설계를 캐묻는 일이 조사·게이트 감시와 같은 컨텍스트에
# 쌓이면 그 자체가 비용입니다. `flow-brief` 가 그 세션에 실을 것을 만듭니다
answer=$(harness/current/bin/flow-ask \
  "설계가 없습니다. \`claude \"\$(harness/current/bin/flow-brief $FLOW_ISSUE)\"\` 로 새 세션을 띄우거나, main 이 \`writing-a-spec\` skill 로 ${d#"$PWD"/}/spec.md 를 씁니다." \
  "완료" "설계 없이 진행")

case "$answer" in
  "설계 없이 진행")
    # 막지 않습니다. 다만 이 뒤에 나오는 계획이 무엇을 근거로 선 것인지 아무도
    # 모른다는 사실은 남깁니다
    flow_log "⚠ 설계 없이 갑니다. planner 가 혼자 정합니다"
    exit 0 ;;
esac

[ -f "$d/spec.md" ] || {
  flow_log "✗ spec.md 가 안 나왔습니다 — ${d#"$PWD"/}/"
  exit 1
}
flow_log "설계가 섰습니다 — ${d#"$PWD"/}/spec.md"
