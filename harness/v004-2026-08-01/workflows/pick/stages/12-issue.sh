#!/usr/bin/env bash
# wf:desc 이슈 본문을 받는다
source "$WF_LIB"
wf_fetch_issue "$WF_ISSUE" "$WF_WORK/issue.md" || exit 1

# 착수하는 것은 `Todo` 뿐입니다. `Backlog` 는 아직 막힌 것이고 나머지는 끝난 것입니다.
# 재개는 `In Progress` 라 여기 안 걸립니다
state=$(head -1 "$WF_WORK/issue.md" | sed -nE 's/^[A-Za-z]+-[0-9]+ *\[([^]]*)\].*/\1/p')
case "$state" in
  Todo | "In Progress") ;;
  Backlog)
    wf_log "아직 막힌 이슈입니다 (Backlog). 블로커를 먼저 푸세요"
    exit 1 ;;
  *)
    wf_log "착수할 수 없는 상태입니다 ($state)"
    exit 1 ;;
esac
