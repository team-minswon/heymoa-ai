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
wf_log "브랜치 이름을 정해야 합니다 — <type>/$n/<영문-slug>"
wf_note "사람이 판다"
