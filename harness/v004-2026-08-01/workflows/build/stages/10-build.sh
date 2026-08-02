#!/usr/bin/env bash
# wf:desc 한 세션에서 구현·테스트·문서
# wf:gate gates/ready.sh
# wf:retry 1
source "$WF_LIB"
# 세션 셋으로 나누면 같은 계획을 세 번 읽습니다. 한 번 읽고
# qa 와 docs 는 좁은 지시로 동시에 던집니다
"$WF_AGENTS/build-lead/run.sh" "$WF_ISSUE"
