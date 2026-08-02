#!/usr/bin/env bash
# implementer가 냈다고 할 수 있는 조건.
# "구현했습니다"는 판정이 아닙니다. 커밋과 검사 결과가 판정입니다.
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/assert.sh"

issue="${1:?이슈키가 필요합니다}"
base="${WF_BASE:-dev}"
n=${issue#APP-}

branch=$(git rev-parse --abbrev-ref HEAD 2>/dev/null)
case "$branch" in
  */app-"$n"/*) ok "브랜치 $branch" ;;
  *) bad "이슈 브랜치가 아닙니다: $branch" ;;
esac

commits=$(git rev-list --count "$base..HEAD" 2>/dev/null || echo 0)
[ "$commits" -gt 0 ] && ok "커밋 ${commits}개" || bad "$base 이후 커밋이 없습니다"

[ -z "$(git status --porcelain)" ] && ok "워킹 트리 깨끗" || bad "커밋 안 한 변경이 남았습니다"

no_harness_edits "$base"

verify_four

done_
