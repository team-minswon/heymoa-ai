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

grep -qE '^- \[ \].*`.+`' "$spec" &&
  ok "성공 기준에 판정 명령" || bad "성공 기준에 판정 명령이 없습니다"

# 판정 대상이 산출물 자신뿐이면 순환입니다. APP-320 의 성공 기준 첫 줄이
# `test -f <자기 spec>` 이었고 "판정 명령 있음" 으로 초록이 됐습니다.
# 한 줄에 여러 명령이 이어질 수 있어서 `&& ; |` 로 쪼갠 조각으로 셉니다
outward=$(grep -E '^- \[ \]' "$spec" | grep -oE '`[^`]+`' | tr -d '`' |
  tr '&;|' '\n\n\n' |
  grep -vE '(spec|plan|challenge|review)\.md' |
  grep -cE '[A-Za-z]' || true)
[ "${outward:-0}" -gt 0 ] &&
  ok "산출물 밖을 판정하는 명령" || bad "성공 기준이 산출물 자신만 판정합니다"

# **분량은 안 봅니다.** 이슈마다 크기가 달라서 개수를 요구하면 작은 이슈에
# 없는 대안과 없는 케이스를 지어내게 됩니다. 절이 비어 있지만 않으면 됩니다 —
# "대안이 없습니다. 계약이 고정이라 방법이 하나뿐입니다" 도 판단입니다.
for sec in "검토한 다른 안" "걸쳐 있는 것" "되돌리는 조건"; do
  n=$(sed -n "/^## ${sec}/,/^## /p" "$spec" 2>/dev/null | grep -cE '^[^#[:space:]]' || true)
  [ "${n:-0}" -gt 0 ] && ok "「${sec}」 채움" || bad "「${sec}」이 비었습니다"
done

# 종류가 구현이면 계획과 실패 경로를 봅니다. 조사·결정·문서 이슈에는 없는 것이 정상입니다
if grep -qE '^\*\*종류\*\*: *구현' "$spec"; then
  grep -qE "^\|.*\| *실패 *\|?$" "$spec" &&
    ok "실패 경로 케이스" || bad "구현 이슈인데 테스트 케이스에 실패 갈래가 없습니다"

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
  n=$(grep -cE '^### [0-9]+\.' "$ch" 2>/dev/null || true)
  answered=$(grep -cE '^\| [^-|].*\|' "$d/plan.md" 2>/dev/null || true)
  [ "$answered" -ge "$n" ] &&
    ok "반박 ${n}건에 답함" || bad "반박 ${n}건 중 답이 ${answered}건입니다"
fi

done_
