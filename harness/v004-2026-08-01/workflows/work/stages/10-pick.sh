#!/usr/bin/env bash
# wf:desc 이슈를 정리하고 브랜치를 판다
source "$WF_LIB"
"$WF_BIN/wf" pick "$WF_ISSUE" --mode "${WF_MODE:-attended}"
