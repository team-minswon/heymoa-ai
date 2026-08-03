#!/usr/bin/env bash
# wf:desc 아픈 자리를 찾는다
# wf:on_ok end
# wf:retry 1
source "$WF_LIB"
"$WF_AGENTS/analyst/run.sh" "${WF_ISSUE:-none}" || exit 1
n=0
while IFS= read -r line; do
  n=$((n + 1))
  wf_card "발견$n" "${line#\#\#\# *. }"
done < <(grep -E '^### [0-9]+\.' "$WF_WORK/analyst/findings.md" 2>/dev/null | head -8)
wf_log "발견 ${n}건"
