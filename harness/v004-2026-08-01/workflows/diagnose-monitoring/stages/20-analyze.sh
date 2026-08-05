#!/usr/bin/env bash
# flow:desc 아픈 자리를 찾는다
# flow:on_ok end
# flow:retry 1
source "$FLOW_LIB"
"$FLOW_AGENTS/analyst/run.sh" "${FLOW_ISSUE:-none}" || exit 1
n=0
while IFS= read -r line; do
  n=$((n + 1))
  flow_card "발견$n" "${line#\#\#\# *. }"
done < <(grep -E '^### [0-9]+\.' "$FLOW_WORK/analyst/findings.md" 2>/dev/null | head -8)
flow_log "발견 ${n}건"
