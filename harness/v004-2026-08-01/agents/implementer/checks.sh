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

# 하네스는 사람이 승인해야 바뀝니다. 프롬프트 금지가 아니라 여기서 거절합니다.
# 전부 나열하면 화면을 먹으므로 개수와 맨 앞 셋만 보여줍니다
touched=$(git diff --name-only "$base..HEAD" 2>/dev/null |
  grep -cE '^(harness/|\.claude/|\.codex/|CLAUDE\.md|AGENTS\.md)')
if [ "$touched" -eq 0 ]; then
  ok "하네스 밖만 건드림"
else
  bad "하네스를 ${touched}개 건드렸습니다: $(git diff --name-only "$base..HEAD" |
    grep -E '^(harness/|\.claude/|CLAUDE\.md)' | head -3 | tr '\n' ' ')…"
fi

verify_four

done_
