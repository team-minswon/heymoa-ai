#!/usr/bin/env bash
# wf:desc 한 세션에서 조사·공격·설계
# wf:retry 1
source "$WF_LIB"
# 세 세션으로 나누면 같은 레포를 세 번 읽습니다. 한 번 읽고 못 답하는 것만
# 전문가에게 동시에 던집니다
"$WF_AGENTS/design-lead/run.sh" "$WF_ISSUE"
