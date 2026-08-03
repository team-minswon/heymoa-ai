#!/usr/bin/env bash
# wf:desc 이슈 본문을 받는다
source "$WF_LIB"
wf_fetch_issue "$WF_ISSUE" "$WF_WORK/issue.md" || exit 1

# 끝난 이슈에 착수하지 않습니다. 재개는 `In Progress` 라 여기 안 걸립니다
state=$(head -1 "$WF_WORK/issue.md" | sed -nE 's/^[A-Za-z]+-[0-9]+ *\[([^]]*)\].*/\1/p')
case "$state" in
  Done | Canceled | Duplicate)
    wf_log "이미 끝난 이슈입니다 ($state). 착수하지 않습니다"
    exit 1 ;;
esac
