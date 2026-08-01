#!/usr/bin/env bash
# wf:desc 이슈가 아직 맞는 이슈인가
# wf:gate gates/still-valid.sh
# wf:retry 1
source "$WF_LIB"
"$WF_AGENTS/triager/run.sh" "$WF_ISSUE"
