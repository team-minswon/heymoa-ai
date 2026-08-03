#!/usr/bin/env bash
# wf:desc 이슈 본문을 받는다
#
# `pick` 을 안 거치고 `wf design APP-N` 을 직접 부르는 길이 있습니다. 그 길로
# 들어오면 본문이 없는 채로 설계가 서고, 게이트는 그것을 표시만 하고 통과시켰습니다.
source "$WF_LIB"
wf_fetch_issue "$WF_ISSUE" "$WF_WORK/issue.md" || exit 1

# 폴더와 브랜치는 `pick` 이 만듭니다. 없는 채로 설계를 시작하면 `design-lead` 가
# 검사 단계에서 죽어서, 무엇이 없어서 죽었는지가 그때는 안 보입니다
d=$(ls -d "$PWD"/docs/issues/"$WF_ISSUE"-* 2>/dev/null | head -1)
[ -n "$d" ] || {
  wf_log "이슈 폴더가 없습니다. wf work $WF_ISSUE 로 시작하거나 pick 을 먼저 돌리세요"
  exit 1
}
# 뒤 워크플로는 `$WF_WORK` 가 달라서 폴더에 둔 것만 봅니다
cp "$WF_WORK/issue.md" "$d/issue.md"
