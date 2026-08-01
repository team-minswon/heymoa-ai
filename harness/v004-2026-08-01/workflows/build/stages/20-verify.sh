#!/usr/bin/env bash
# wf:desc 테스트와 문서를 동시에 맞춘다
# wf:retry 1
source "$WF_LIB"
source "$WF_AGENTS/../lib/agent.sh"
# 둘은 서로 안 기댑니다. qa 는 테스트를, docs 는 문서와 주석을 봅니다.
# 순서대로 돌리면 뒤엣것이 앞엣것을 기다릴 이유가 없는데 기다립니다
agent_par "$WF_ISSUE" qa-engineer docs-engineer
