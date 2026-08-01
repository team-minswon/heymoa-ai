#!/usr/bin/env bash
# wf:desc 도메인 전문가가 설계를 본다
source "$WF_LIB"
source "$WF_AGENTS/../lib/agent.sh"

d=$(ls -d "$PWD"/docs/issues/"$WF_ISSUE"-* 2>/dev/null | head -1)
spec="$d/spec.md"
[ -f "$spec" ] || { wf_log "spec 이 없습니다"; exit 1; }

# 설계가 건드리는 자리를 보고 붙일 전문가를 고릅니다.
# 전부 붙이면 안 볼 사람이 보고, 아무도 안 붙이면 아는 함정을 구현 뒤에 만납니다
who=()
grep -qE '`(src/heymoa/infrastructure/agent/|src/heymoa/presentation/)' "$spec" && who+=(langgraph-engineer)
grep -qE '`(src/heymoa/infrastructure/llm/|src/heymoa/infrastructure/observability/|tests/eval/|docs/llmops/)' "$spec" && who+=(llmops-engineer)
grep -qE '`(harness/|\.claude/|CLAUDE\.md|AGENTS\.md)' "$spec" && who+=(harness-workflow-engineer)

if [ ${#who[@]} -eq 0 ]; then
  wf_log "도메인 전문가가 붙을 자리가 없습니다"
  exit 0
fi
wf_log "붙는 전문가: ${who[*]}"
agent_par "$WF_ISSUE" "${who[@]}"
