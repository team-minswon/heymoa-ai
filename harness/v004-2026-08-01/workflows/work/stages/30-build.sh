#!/usr/bin/env bash
# wf:desc 구현하고 테스트와 문서를 맞춘다
source "$WF_LIB"
# 구현 이슈가 아니면 여기서 끝냅니다. 설계가 산출물인 이슈가 있습니다
d=$(ls -d "$PWD"/docs/issues/"$WF_ISSUE"-* 2>/dev/null | head -1)
if ! grep -qE '^\*\*종류\*\*: *구현' "$d/spec.md" 2>/dev/null; then
  wf_log "구현 이슈가 아닙니다. 설계로 끝냅니다"
  wf_goto end
  exit 0
fi
"$WF_BIN/wf" build "$WF_ISSUE" --mode "${WF_MODE:-attended}"
