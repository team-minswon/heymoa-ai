#!/usr/bin/env bash
# wf:desc 이슈 본문을 받는다
#
# 워크플로마다 자기 자리에 받습니다. `$WF_WORK` 는 워크플로별로 갈리고, 본문은
# 레포에 남길 것이 아니라 이번 실행에만 쓰는 것입니다. 원본은 Linear 에 있습니다.
source "$WF_LIB"
wf_fetch_issue "$WF_ISSUE" "$WF_WORK/issue.md" || exit 1

# 폴더와 브랜치는 `pick` 이 만듭니다. 없는 채로 설계를 시작하면 `design-lead` 가
# 검사 단계에서 죽어서, 무엇이 없어서 죽었는지가 그때는 안 보입니다
ls -d "$PWD"/docs/issues/"$WF_ISSUE"-* >/dev/null 2>&1 || {
  wf_log "이슈 폴더가 없습니다. wf work $WF_ISSUE 로 시작하거나 pick 을 먼저 돌리세요"
  exit 1
}
