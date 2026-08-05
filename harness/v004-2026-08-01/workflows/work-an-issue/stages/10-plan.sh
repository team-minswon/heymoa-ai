#!/usr/bin/env bash
# wf:desc 조사하고 설계한다
# wf:retry 1
source "$WF_LIB"
# 조사·공격·설계를 나누면 같은 레포를 세 번 읽습니다. 하나로 접었을 때
# 1,468초가 110초가 됐습니다
"$WF_AGENTS/planner/run.sh" "$WF_ISSUE"
