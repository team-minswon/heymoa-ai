#!/usr/bin/env bash
# wf:desc 계획대로 구현한다
# wf:gate gates/ready.sh
# wf:retry 1
source "$WF_LIB"
"$WF_AGENTS/implementer/run.sh" "$WF_ISSUE"
