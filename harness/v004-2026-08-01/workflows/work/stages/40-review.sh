#!/usr/bin/env bash
# wf:desc 리뷰 회차를 돌린다
# wf:on_ok end
source "$WF_LIB"
"$WF_BIN/wf" review "$WF_ISSUE" --mode "${WF_MODE:-attended}"
