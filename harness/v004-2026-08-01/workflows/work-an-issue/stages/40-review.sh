#!/usr/bin/env bash
# flow:desc 다른 모델에게 리뷰를 받는다
# flow:on_ok end
source "$FLOW_LIB"
source "$(dirname "$FLOW_LIB")/assert.sh"

# 검사 넷이 먼저입니다. 통과 못 한 코드를 리뷰에 보내면 지적이 그것으로 덮입니다
verify_four || exit 1

# 여기가 유일한 다른 눈입니다. 직군을 셋으로 접으면서 적대적 리뷰를 codex 가 맡습니다
prompt="$PWD/.claude/skills/code-review/codex-review-prompt.md"
out="$FLOW_WORK/review.md"

# **리뷰를 못 받은 것은 실패입니다.** 조용히 넘어가면 다른 눈이 하나도 없는 채로
# 병합까지 갑니다
command -v codex >/dev/null 2>&1 || {
  flow_log "✗ codex 가 없어 리뷰를 못 받았습니다"
  exit 1
}
[ -f "$prompt" ] || {
  flow_log "✗ 리뷰 프롬프트가 없습니다 — ${prompt#"$PWD"/}"
  exit 1
}

# **상한을 겁니다.** 응답 없는 회차 하나가 무인 실행을 통째로 세웁니다.
# 실측은 2~4분이라 그 두 배쯤 둡니다
perl -e 'alarm(shift); exec(@ARGV)' "${FLOW_REVIEW_TIMEOUT:-600}" \
  codex review "$(cat "$prompt")" >"$out" 2>&1 || {
  flow_log "✗ codex 리뷰가 실패했거나 상한을 넘겼습니다 — ${out#"$PWD"/}"
  exit 1
}

# 라벨은 `[P1]` 처럼 대괄호 안에 옵니다. 줄 어디에 있든 잡습니다 — 마크다운 목록으로
# 오든 JSON 필드 안에 오든 P1 은 P1 입니다
n=$(grep -coE '\[(P1|P2)\]' "$out" 2>/dev/null || true)

if [ "${n:-0}" -eq 0 ]; then
  # **못 찾은 것과 없는 것은 다릅니다.** 형식이 바뀌어 아무것도 못 읽었을 때
  # 0건으로 세면 그것이 곧 실패 은폐입니다. 없다고 적힌 것을 확인합니다
  grep -q 'P1·P2 없음' "$out" || {
    flow_log "✗ 리뷰 결과를 못 읽었습니다. 형식이 바뀌었는지 봅니다 — ${out#"$PWD"/}"
    exit 1
  }
  flow_log "codex 리뷰 — P1·P2 없음 · ${out#"$PWD"/}"
  exit 0
fi

# **지적이 있으면 고치러 돌아갑니다.** 여기서 그냥 실패로 끝내면 무인 실행은
# 고칠 기회가 없고, 사람은 아침에 「실패」 한 줄만 봅니다.
#
# **예산은 사람이 없는 자리에만 둡니다.** 사람이 앉아 있으면 몇 번째 회차든 보고
# 멈출 수 있습니다. 없는 자리에서 무한히 도는 것만 비용이고, 무엇이 재귀인지는
# 셸이 못 가립니다
rounds=$(cat "$FLOW_WORK/review-rounds" 2>/dev/null || echo 0)
if [ "${FLOW_MODE:-attended}" = unattended ]; then
  budget=${FLOW_REVIEW_ROUNDS:-2}
  if [ "$rounds" -ge "$budget" ]; then
    flow_log "✗ P1·P2 ${n}건 · 되돌리기 ${budget}회를 다 썼습니다. 사람이 봐야 합니다"
    exit 1
  fi
fi
printf '%s' "$((rounds + 1))" >"$FLOW_WORK/review-rounds"
flow_log "P1·P2 ${n}건 — 구현으로 돌아갑니다 ($((rounds + 1))회째)"
# **되돌아가는 것은 정상 흐름입니다.** 실패로 반환하면 러너가 그것을 기억해서,
# 고친 뒤 리뷰가 통과해도 워크플로 전체가 실패로 끝납니다
flow_goto 20-implement
exit 0
