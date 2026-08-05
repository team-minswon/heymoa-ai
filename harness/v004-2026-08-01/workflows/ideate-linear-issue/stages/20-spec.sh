#!/usr/bin/env bash
# wf:desc 정한 것을 이슈와 이력으로 남긴다
# wf:gate gates/spec.sh
# wf:on_ok end
source "$WF_LIB"
k=$(cat "$WF_WORK/issue-key" 2>/dev/null)
d=$(ls "$PWD"/docs/ideation/"$k"-*.md 2>/dev/null | head -1)
wf_log "남았습니다 — ${d#"$PWD"/}"
wf_log "다음은 flow work-an-issue $k 입니다"
