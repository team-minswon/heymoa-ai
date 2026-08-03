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

# 이름을 못 정하면 여기서 멈춥니다. 그냥 통과시키면 다음 단계가 `$base` 를
# slug 로 읽어 `docs/issues/APP-N-dev` 같은 폴더를 만듭니다
slug="${WF_SLUG:-}"
if [ -z "$slug" ]; then
  wf_log "브랜치 이름이 필요합니다 — WF_SLUG 로 <영문-slug> 를 주세요"
  wf_log "예: WF_SLUG=harness-loop-tests wf pick $WF_ISSUE"
  exit 1
fi
type="${WF_TYPE:-chore}"
git checkout -q -B "$type/$n/$slug" || exit 1
wf_log "브랜치: $type/$n/$slug"
