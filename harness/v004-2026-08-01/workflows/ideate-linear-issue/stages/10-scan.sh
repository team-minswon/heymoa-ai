#!/usr/bin/env bash
# wf:desc 상을 차린다
# wf:on_ok end
# wf:retry 1
source "$WF_LIB"
"$WF_AGENTS/scout/run.sh" "${WF_ISSUE:-none}" || exit 1
n=0
while IFS= read -r line; do
  n=$((n + 1))
  wf_card "$n" "${line#\#\#\# *. }"
done < <(grep -E '^### [0-9]+\.' "$WF_WORK/scout/candidates.md" 2>/dev/null | head -8)
wf_log "후보 ${n}건"
