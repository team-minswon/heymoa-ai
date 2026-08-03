#!/usr/bin/env bash
# challenger가 냈다고 할 수 있는 조건. 반박이 없으면 안 본 것으로 봅니다.
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/assert.sh"

d=$(issue_dir "${1:?이슈키가 필요합니다}")
[ -n "$d" ] || { bad "이슈 폴더가 없습니다: docs/issues/$1-*"; done_; exit; }
ch="$d/challenge.md"

have_file "$ch" "challenge.md"
[ -f "$ch" ] || { done_; exit; }

sections_of "$(templates_dir)/challenge.md" "$ch" challenger
at_least "$ch" '^### [0-9]+\.' 1 "반박"
at_least "$ch" '^- \*\*심각도\*\*: *`?(치명|높음|보통|낮음)' 1 "심각도가 붙은 반박"
done_
