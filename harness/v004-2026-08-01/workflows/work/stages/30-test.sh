#!/usr/bin/env bash
# wf:desc 경계와 실패를 덮는다
# wf:retry 1
source "$WF_LIB"
# 구현자가 자기 실패 경로를 덮지 못하는 자리를 다른 눈이 봅니다
"$WF_AGENTS/tester/run.sh" "$WF_ISSUE"
