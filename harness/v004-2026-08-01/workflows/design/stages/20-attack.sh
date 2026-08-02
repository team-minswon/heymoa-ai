#!/usr/bin/env bash
# wf:desc 공격과 도메인 검토를 동시에
# wf:retry 1
source "$WF_LIB"
source "$WF_AGENTS/../lib/agent.sh"

# 둘 다 조사 절만 읽으므로 서로 안 기댑니다. 순서대로 돌리면 뒤엣것이
# 기다릴 이유가 없는데 기다립니다
who=(challenger)
spec="$(ls -d "$PWD"/docs/issues/"$WF_ISSUE"-* 2>/dev/null | head -1)/spec.md"
grep -qE '`(src/heymoa/infrastructure/agent/|src/heymoa/presentation/)' "$spec" 2>/dev/null && who+=(langgraph-engineer)
grep -qE '`(src/heymoa/infrastructure/llm/|src/heymoa/infrastructure/observability/|tests/eval/|docs/llmops/)' "$spec" 2>/dev/null && who+=(llmops-engineer)
grep -qE '`(harness/|\.claude/|CLAUDE\.md|AGENTS\.md)' "$spec" 2>/dev/null && who+=(harness-workflow-engineer)

wf_log "동시에: ${who[*]}"
agent_par "$WF_ISSUE" "${who[@]}"
