#!/usr/bin/env bash
# build-lead가 냈다고 할 수 있는 조건.
# 검사 넷은 여기서 안 봅니다. 마지막 단계가 한 번만 봅니다.
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/assert.sh"

issue="${1:?이슈키가 필요합니다}"
base="${WF_BASE:-dev}"
d=$(issue_dir "$issue")

branch=$(git rev-parse --abbrev-ref HEAD 2>/dev/null)
n=${issue#APP-}
case "$branch" in
  *"$n"*) ok "브랜치 $branch" ;;
  *) bad "이슈 브랜치가 아닙니다: $branch" ;;
esac

commits=$(git rev-list --count "$base..HEAD" 2>/dev/null || echo 0)
[ "$commits" -gt 0 ] && ok "커밋 ${commits}개" || bad "$base 이후 커밋이 없습니다"
[ -z "$(git status --porcelain)" ] && ok "워킹 트리 깨끗" || bad "커밋 안 한 변경이 남았습니다"

no_harness_edits "$base"

# 다른 눈이 실제로 붙었나. spec 의 케이스만큼 단언이 늘어야 합니다
want=$(count_in "$d/spec.md" '^\| *[0-9]+ *\|')
got=$(git diff -U0 "$base..HEAD" -- 'tests/**' 2>/dev/null | count_of '^\+ *(assert|with pytest\.raises)')
if [ "${want:-0}" -eq 0 ]; then
  ok "테스트 케이스 표가 없는 이슈입니다"
elif [ "${got:-0}" -ge "${want:-0}" ]; then
  ok "케이스 ${want}개에 단언 ${got}개"
else
  bad "케이스 ${want}개인데 늘어난 단언이 ${got}개입니다"
fi

empty=$(git diff -U0 "$base..HEAD" -- 'tests/**' 2>/dev/null | count_of '^\+ *assert (True|1)\b')
[ "${empty:-0}" -eq 0 ] && ok "빈 단언 없음" || bad "assert True가 ${empty}개 있습니다"
done_
