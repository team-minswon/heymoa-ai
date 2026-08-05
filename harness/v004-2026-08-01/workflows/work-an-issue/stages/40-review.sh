#!/usr/bin/env bash
# wf:desc 다른 모델에게 리뷰를 받는다
# wf:on_ok end
source "$WF_LIB"
source "$(dirname "$WF_LIB")/assert.sh"

# 검사 넷이 먼저입니다. 빨간 코드를 리뷰에 보내면 지적이 그것으로 덮입니다
verify_four || exit 1

# 여기가 유일한 다른 눈입니다. 직군을 셋으로 접으면서 적대적 리뷰를 codex 가 맡습니다
prompt="$PWD/.claude/skills/code-review/codex-review-prompt.md"
out="$WF_WORK/review.md"
if command -v codex >/dev/null 2>&1 && [ -f "$prompt" ]; then
  codex review "$(cat "$prompt")" >"$out" 2>&1
  n=$(grep -cE '^\s*[-*] *\*\*(P1|P2)\*\*' "$out" 2>/dev/null | head -1)
  wf_log "codex 리뷰 — P1·P2 ${n:-0}건 · ${out#"$PWD"/}"
else
  wf_log "codex 를 못 찾았습니다. 리뷰 없이 넘어갑니다"
fi
