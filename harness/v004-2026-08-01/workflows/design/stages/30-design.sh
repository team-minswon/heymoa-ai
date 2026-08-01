#!/usr/bin/env bash
# wf:desc 무엇을 바꾸고 어떻게 검증하나
# wf:gate gates/survey.sh
# wf:retry 1
source "$WF_LIB"
"$WF_AGENTS/designer/run.sh" "$WF_ISSUE"
