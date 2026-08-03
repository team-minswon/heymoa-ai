#!/usr/bin/env bash
# wf:desc 이슈 본문을 받는다
#
# `pick` 을 안 거치고 `wf design APP-N` 을 직접 부르는 길이 있습니다. 그 길로
# 들어오면 본문이 없는 채로 설계가 서고, 게이트는 그것을 표시만 하고 통과시켰습니다.
source "$WF_LIB"
wf_fetch_issue "$WF_ISSUE" "$WF_WORK/issue.md" || exit 1

# 폴더가 이미 있으면 거기에도 둡니다. 뒤 워크플로는 `$WF_WORK` 가 달라서 여기서만 봅니다
d=$(ls -d "$PWD"/docs/issues/"$WF_ISSUE"-* 2>/dev/null | head -1)
[ -n "$d" ] && cp "$WF_WORK/issue.md" "$d/issue.md"
exit 0
