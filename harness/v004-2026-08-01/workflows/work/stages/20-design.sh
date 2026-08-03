#!/usr/bin/env bash
# wf:desc 조사하고 공격하고 설계한다
source "$WF_LIB"
"$WF_BIN/wf" design "$WF_ISSUE" --mode "${WF_MODE:-attended}"
