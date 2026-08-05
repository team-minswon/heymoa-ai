#!/usr/bin/env bash
# wf:desc 다른 모델에게 리뷰를 받는다
# wf:on_ok end
source "$WF_LIB"
source "$(dirname "$WF_LIB")/assert.sh"

# 검사 넷이 먼저입니다. 통과 못 한 코드를 리뷰에 보내면 지적이 그것으로 덮입니다
verify_four || exit 1

# 여기가 유일한 다른 눈입니다. 직군을 셋으로 접으면서 적대적 리뷰를 codex 가 맡습니다
prompt="$PWD/.claude/skills/code-review/codex-review-prompt.md"
out="$WF_WORK/review.md"

# **리뷰를 못 받은 것은 실패입니다.** 조용히 넘어가면 다른 눈이 하나도 없는 채로
# 병합까지 갑니다
command -v codex >/dev/null 2>&1 || {
  wf_log "✗ codex 가 없어 리뷰를 못 받았습니다"
  exit 1
}
[ -f "$prompt" ] || {
  wf_log "✗ 리뷰 프롬프트가 없습니다 — ${prompt#"$PWD"/}"
  exit 1
}

codex review "$(cat "$prompt")" >"$out" 2>&1 || {
  wf_log "✗ codex 리뷰가 실패했습니다 — ${out#"$PWD"/}"
  exit 1
}

# 리뷰는 `- [P1][blast] 한 줄 요약` 형식으로 답니다. 라벨이 대괄호 안에 있습니다
n=$(grep -cE '^[[:space:]]*[-*][[:space:]]*\[(P1|P2)\]' "$out" 2>/dev/null || true)
wf_log "codex 리뷰 — P1·P2 ${n:-0}건 · ${out#"$PWD"/}"

# P1·P2 는 병합을 막습니다. 여기서 통과시키면 게이트가 있으나 마나입니다
[ "${n:-0}" -eq 0 ] || {
  wf_log "✗ P1·P2 가 ${n}건 남았습니다. 고치고 다시 돌립니다"
  exit 1
}
