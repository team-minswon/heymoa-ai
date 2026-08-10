#!/usr/bin/env bash
# flow:desc 조사하고 설계한다
# flow:retry 1
source "$FLOW_LIB"
# 조사·공격·설계를 나누면 같은 레포를 세 번 읽습니다. 하나로 접었을 때
# 1,468초가 110초가 됐습니다
#
# 게이트가 되돌렸으면 무엇을 고치라고 했는지가 그 파일에 있습니다. 없으면 첫 회차라
# `agent_run` 이 그냥 넘어갑니다
"$FLOW_AGENTS/planner/run.sh" "$FLOW_ISSUE" "$FLOW_WORK/plan-feedback.md"
