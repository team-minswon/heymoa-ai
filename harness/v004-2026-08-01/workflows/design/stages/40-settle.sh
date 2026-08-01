#!/usr/bin/env bash
# wf:desc 설계 확정
# wf:gate gates/design.sh
# wf:on_ok end
source "$WF_LIB"
d=$(ls -d "$PWD"/docs/issues/"$WF_ISSUE"-* 2>/dev/null | head -1)
wf_log "설계가 섰습니다 — ${d#"$PWD"/}"
grep -qE '^\*\*종류\*\*: *구현' "$d/spec.md" 2>/dev/null &&
  wf_log "다음은 build 입니다" || wf_log "구현 이슈가 아니라 여기서 끝납니다"
