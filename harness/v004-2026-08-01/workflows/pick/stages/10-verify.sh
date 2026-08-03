#!/usr/bin/env bash
# wf:desc 이슈가 아직 유효한가
source "$WF_LIB"
# 이슈는 며칠 전 상태를 적어 둔 것이라 이미 구현돼 있을 수 있습니다.
# APP-99와 APP-100이 실제로 다른 이슈를 하다가 닫혔습니다.
d=$(ls -d "$PWD"/docs/issues/"$WF_ISSUE"-* 2>/dev/null | head -1)
if [ -n "$d" ]; then
  wf_log "이미 폴더가 있습니다 — ${d#"$PWD"/}"
  wf_note "이어서 합니다"
else
  wf_log "새 이슈입니다"
fi
