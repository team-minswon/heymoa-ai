#!/usr/bin/env bash
# wf:desc 지금 어떻게 생겼나
# wf:retry 1
source "$WF_LIB"
"$WF_AGENTS/surveyor/run.sh" "$WF_ISSUE"
