#!/usr/bin/env bash
# wf:desc 이슈 본문을 받는다
source "$WF_LIB"
wf_fetch_issue "$WF_ISSUE" "$WF_WORK/issue.md" || exit 1
