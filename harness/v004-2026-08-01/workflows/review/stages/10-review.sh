#!/usr/bin/env bash
# wf:desc codex 회차를 돌린다
# wf:retry 1
source "$WF_LIB"
"$WF_AGENTS/reviewer/run.sh" "$WF_ISSUE"
