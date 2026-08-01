#!/usr/bin/env bash
# qa-engineer가 냈다고 할 수 있는 조건.
# 테스트를 몇 개 늘렸는지가 아니라, 설계가 적어 둔 케이스를 덮었는지를 봅니다.
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/assert.sh"

issue="${1:?이슈키가 필요합니다}"
base="${WF_BASE:-dev}"
d=$(issue_dir "$issue")
[ -n "$d" ] || { bad "이슈 폴더가 없습니다: docs/issues/$issue-*"; done_; exit; }

added=$(git diff --name-only "$base..HEAD" -- 'tests/**' 2>/dev/null | wc -l | tr -d ' ')
[ "$added" -gt 0 ] && ok "테스트 파일 ${added}개" || bad "$base 이후 테스트 변경이 없습니다"

# 설계의 케이스 수만큼은 단언이 늘어야 합니다. 표만 있고 테스트가 없으면 거짓말입니다
want=$(grep -cE '^\| *[0-9]+ *\|' "$d/spec.md" 2>/dev/null || echo 0)
got=$(git diff -U0 "$base..HEAD" -- 'tests/**' 2>/dev/null | grep -cE '^\+ *(assert|with pytest\.raises)' || echo 0)
if [ "$want" -eq 0 ]; then
  bad "spec에 테스트 케이스 표가 없습니다"
elif [ "$got" -ge "$want" ]; then
  ok "케이스 ${want}개에 단언 ${got}개"
else
  bad "케이스 ${want}개인데 늘어난 단언이 ${got}개입니다"
fi

# assert True 는 통과가 아니라 거짓말입니다
empty=$(git diff -U0 "$base..HEAD" -- 'tests/**' 2>/dev/null |
  grep -cE '^\+ *assert (True|1)\b' || echo 0)
[ "$empty" -eq 0 ] && ok "빈 단언 없음" || bad "assert True가 ${empty}개 있습니다"

if uv run pytest -q -m "not eval and not integration and not e2e" >/dev/null 2>&1; then
  ok "테스트 통과"
else
  bad "테스트가 실패합니다"
fi
done_
