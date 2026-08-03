#!/usr/bin/env bash
# wf:desc 브랜치를 판다
source "$WF_LIB"
base="${WF_BASE:-dev}"
n=$(printf '%s' "$WF_ISSUE" | tr 'A-Z' 'a-z')

cur=$(git rev-parse --abbrev-ref HEAD)
case "$cur" in
  */"$n"/*) wf_log "이미 그 브랜치입니다 — $cur"; exit 0 ;;
esac

[ -z "$(git status --porcelain)" ] || {
  wf_log "커밋 안 한 변경이 있습니다. 먼저 정리하세요"
  exit 1
}
git fetch origin -q && git checkout -q "$base" && git reset -q --hard "origin/$base" || exit 1

# slug 는 `triager` 가 읽어 둔 이슈 제목에서 만듭니다. 사람에게 환경변수를
# 요구하면 문서에 적힌 `wf work APP-N` 이 그냥 안 돕니다
slug="${WF_SLUG:-}"
if [ -z "$slug" ]; then
  slug=$(sed -n 's/^# *//p' "$WF_WORK/triager/report.md" 2>/dev/null | head -1)
  slug=$(printf '%s' "$slug" | tr 'A-Z' 'a-z' |
    sed 's/APP-[0-9]*//I; s/[^a-z0-9]\{1,\}/-/g; s/^-*//; s/-*$//' | cut -c1-40)
fi
[ -n "$slug" ] || slug="issue"
type="${WF_TYPE:-chore}"

# 있는 브랜치는 이어서 씁니다. `-B` 로 덮으면 중단한 작업의 커밋이 날아갑니다
br="$type/$n/$slug"
if git show-ref -q --verify "refs/heads/$br"; then
  git checkout -q "$br" || exit 1
  wf_log "브랜치를 이어 씁니다: $br"
else
  git checkout -q -b "$br" || exit 1
  wf_log "브랜치: $br"
fi
