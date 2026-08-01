#!/usr/bin/env bash
# challenger가 냈다고 할 수 있는 조건. 0건은 안 봤다는 뜻이라 통과가 아닙니다.
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/assert.sh"

d=$(issue_dir "${1:?이슈키가 필요합니다}")
[ -n "$d" ] || { bad "이슈 폴더가 없습니다: docs/issues/$1-*"; done_; exit; }
chal="$d/challenge.md"

have_file "$chal" "challenge.md"
[ -f "$chal" ] || { done_; exit; }

at_least "$chal" '^\| *[0-9]+ *\|' 1 "반박"
n=$(grep -cE '^\| *[0-9]+ *\|' "$chal" 2>/dev/null || echo 0)
s=$(grep -cE '\| *(blast|blocking|local) *\|?' "$chal" 2>/dev/null || echo 0)
[ "$s" -ge "$n" ] && ok "심각도가 붙은 반박 ($s/$n)" || bad "심각도 없는 반박 $((n - s))개"
done_
