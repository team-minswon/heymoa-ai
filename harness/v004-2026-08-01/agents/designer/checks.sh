#!/usr/bin/env bash
# designer가 냈다고 할 수 있는 조건.
# 설계를 잘했는지가 아니라, 판단해야 할 자리를 비우지 않았는지를 봅니다.
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/assert.sh"

issue="${1:?이슈키가 필요합니다}"
d=$(issue_dir "$issue")
[ -n "$d" ] || { bad "이슈 폴더가 없습니다: docs/issues/$issue-*"; done_; exit; }
tpl=$(templates_dir)
spec="$d/spec.md"

have_file "$spec" "spec.md"
[ -f "$spec" ] || { done_; exit; }

sections_of "$tpl/spec.md" "$spec" designer

# 비교가 없으면 고른 것이 아니라 처음 떠오른 것입니다
at_least "$spec" '^\| [^<|].*\|.*\|.*\|$' 3 "표 행"
grep -qE '^- \[ \].*`.+`' "$spec" &&
  ok "성공 기준에 판정 명령" || bad "성공 기준에 판정 명령이 없습니다"

# 정상 경로만 있으면 구색용 테스트가 됩니다
for kind in 경계 실패; do
  grep -qE "^\|.*\| *${kind} *\|?$" "$spec" &&
    ok "${kind} 케이스" || bad "테스트 케이스에 ${kind} 갈래가 없습니다"
done

# 종류가 구현이면 계획도 냅니다
if grep -qE '^\*\*종류\*\*: *구현 *$' "$spec"; then
  plan="$d/plan.md"
  have_file "$plan" "plan.md"
  if [ -f "$plan" ]; then
    sections_of "$tpl/plan.md" "$plan" designer
    at_least "$plan" '^- \*\*검증\*\*' 1 "검증 명령이 붙은 태스크"
    at_least "$plan" '^- \*\*덮는 케이스\*\*' 1 "케이스를 가리키는 태스크"
  fi
else
  ok "구현 이슈가 아니라 plan.md는 안 봅니다"
fi

# challenge가 있으면 답하지 않은 반박이 없어야 합니다
ch="$d/challenge.md"
if [ -f "$ch" ]; then
  n=$(grep -cE '^### [0-9]+\.' "$ch" 2>/dev/null || echo 0)
  answered=$(grep -cE '^\| [^-|].*\|' "$d/plan.md" 2>/dev/null || echo 0)
  [ "$answered" -ge "$n" ] &&
    ok "반박 ${n}건에 답함" || bad "반박 ${n}건 중 답이 ${answered}건입니다"
fi

done_
