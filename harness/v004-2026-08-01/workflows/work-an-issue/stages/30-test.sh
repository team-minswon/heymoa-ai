#!/usr/bin/env bash
# flow:desc 경계와 실패를 덮는다
# flow:retry 1
source "$FLOW_LIB"
# 구현자가 자기 실패 경로를 덮지 못하는 자리를 다른 눈이 봅니다
"$FLOW_AGENTS/tester/run.sh" "$FLOW_ISSUE"
