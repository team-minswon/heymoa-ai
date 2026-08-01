#!/usr/bin/env bash
# planner가 냈다고 할 수 있는 조건. 좋은 설계인지는 안 봅니다 — 형식만 거릅니다.
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/assert.sh"

d=$(issue_dir "${1:?이슈키가 필요합니다}")
[ -n "$d" ] || { bad "이슈 폴더가 없습니다: docs/issues/$1-*"; done_; exit; }
spec="$d/spec.md"; plan="$d/plan"; chal="$d/challenge.md"

have_file "$spec" "spec.md"
have_file "$plan/README.md" "plan/README.md"
[ -f "$spec" ] && [ -f "$plan/README.md" ] || { done_; exit; }

for s in "무엇을 바꾸나" "어떻게 도나" "안 하는 것" "성공 기준" "되돌리는 조건"; do
  have_section "$spec" "$s"
done
at_least "$spec" '^```mermaid' 2 "spec의 그림"
at_least "$spec" '^- \[ \]' 3 "성공 기준"
at_least "$plan/README.md" '^```mermaid' 1 "순서 그래프"

# 태스크 하나가 파일 하나입니다. 목록과 파일이 어긋나면 implementer가 빠뜨립니다
listed=$(grep -cE '^- \[T[0-9]+\]\(' "$plan/README.md" 2>/dev/null || true)
files=$(find "$plan" -maxdepth 1 -name 'T[0-9]*-*.md' 2>/dev/null | wc -l | tr -d ' ')
if [ "${files:-0}" -lt 2 ]; then
  bad "태스크 파일이 ${files}개 (최소 2)"
elif [ "${listed:-0}" -ne "${files:-0}" ]; then
  bad "목록 ${listed}개와 파일 ${files}개가 어긋남"
else
  ok "태스크 ${files}개"
fi

# 검증이 없는 태스크는 끝난 것을 아무도 모릅니다
missing=""
while IFS= read -r t; do
  grep -qE '^- *검증:' "$t" || missing+=" ${t##*/}"
done < <(find "$plan" -maxdepth 1 -name 'T[0-9]*-*.md' 2>/dev/null)
[ -z "$missing" ] && ok "태스크마다 검증" || bad "검증이 없는 태스크:${missing}"

# 반박이 있으면 전부 처리했는지 봅니다. 하나라도 남으면 게이트를 못 넘습니다
if [ -f "$chal" ]; then
  c=$(grep -cE '^\| *[0-9]+ *\|' "$chal" 2>/dev/null || true)
  h=$(grep -cE '^\| *[0-9]+ *\| *(수용|반려) *\|' "$spec" 2>/dev/null || true)
  [ "${h:-0}" -ge "${c:-0}" ] && ok "반박 처리 (${h}/${c})" || bad "안 다룬 반박 $((c - h))개"
fi
done_
