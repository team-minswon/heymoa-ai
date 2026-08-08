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

# **설계는 사람과 정하고 옵니다.** 없으면 `planner` 가 혼자 정하고, 무엇을 왜 그렇게
# 했는지가 코드에만 남습니다. 실제로 APP-409 의 첫 판이 그렇게 돌아 게이트가
# "이력 없음" 을 띄웠고, 계약을 잘못 읽은 계획이 승인 직전까지 갔습니다.
[ -f "$d/spec.md" ] || {
  flow_log "설계가 없습니다. main 에서 \`writing-a-spec\` skill 로 ${d#"$PWD"/}spec.md 를 먼저 쓰세요"
  exit 1
}
