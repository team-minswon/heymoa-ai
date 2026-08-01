#!/usr/bin/env bash
# wf:desc 설계를 미리 공격한다
# wf:retry 1
source "$WF_LIB"
"$WF_AGENTS/challenger/run.sh" "$WF_ISSUE"
