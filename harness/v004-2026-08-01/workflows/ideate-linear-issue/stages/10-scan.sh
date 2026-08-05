#!/usr/bin/env bash
# flow:desc 상을 차린다
# flow:on_ok end
# flow:retry 1
source "$FLOW_LIB"
"$FLOW_AGENTS/scout/run.sh" "${FLOW_ISSUE:-none}" || exit 1
n=0
while IFS= read -r line; do
  n=$((n + 1))
  flow_card "$n" "${line#\#\#\# *. }"
done < <(grep -E '^### [0-9]+\.' "$FLOW_WORK/scout/candidates.md" 2>/dev/null | head -8)
flow_log "후보 ${n}건"
