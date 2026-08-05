#!/usr/bin/env bash
# flow:desc 정한 것을 이슈와 이력으로 남긴다
# flow:gate gates/spec.sh
# flow:on_ok end
source "$FLOW_LIB"
k=$(cat "$FLOW_WORK/issue-key" 2>/dev/null)
d=$(ls "$PWD"/docs/ideation/"$k"-*.md 2>/dev/null | head -1)
flow_log "남았습니다 — ${d#"$PWD"/}"
flow_log "다음은 flow work-an-issue $k 입니다"
