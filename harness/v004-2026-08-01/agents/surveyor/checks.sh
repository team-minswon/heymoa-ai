#!/usr/bin/env bash
# surveyor가 냈다고 할 수 있는 조건. 읽었는지를 경로 실재로 봅니다.
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/assert.sh"

d=$(issue_dir "${1:?이슈키가 필요합니다}")
[ -n "$d" ] || { bad "이슈 폴더가 없습니다: docs/issues/$1-*"; done_; exit; }
spec="$d/spec.md"

have_file "$spec" "spec.md"
[ -f "$spec" ] || { done_; exit; }

sections_of "$(templates_dir)/spec.md" "$spec" surveyor
at_least "$spec" '^[^#]' 3 "본문 줄"
paths_exist "$spec" 3
done_
