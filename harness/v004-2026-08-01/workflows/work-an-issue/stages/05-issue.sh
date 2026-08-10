#!/usr/bin/env bash
# flow:desc 이슈 본문을 받는다
#
# 원본은 Linear 에 있습니다. 여기 받는 것은 이번 실행에만 쓰는 사본이라
# 레포에 남기지 않습니다
source "$FLOW_LIB"
flow_fetch_issue "$FLOW_ISSUE" "$FLOW_WORK/issue.md" || exit 1

# 폴더와 브랜치는 사람이 만듭니다. 무엇을 할지 고르는 것이 사람의 일이라
# `pick` 을 워크플로에서 뺐습니다
d=$(ls -d "$PWD"/docs/issues/"$FLOW_ISSUE"-* 2>/dev/null | head -1)
[ -n "$d" ] || {
  flow_log "이슈 폴더가 없습니다. docs/issues/$FLOW_ISSUE-<slug>/ 를 먼저 만드세요"
  exit 1
}

# 설계가 없으면 여기서 막지 않고 `08-design` 이 사람을 부릅니다. 폴더만 봅니다
