#!/usr/bin/env bash
# scout가 냈다고 할 수 있는 조건. 근거 없는 후보는 후보가 아닙니다.
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/assert.sh"

out="${FLOW_WORK:-.harness/runs/adhoc}/scout/candidates.md"
have_file "$out" "candidates.md"
[ -f "$out" ] || { done_; exit; }

at_least "$out" '^### [0-9]+\.' 3 "후보"
at_least "$out" '^- \*\*근거\*\*' 3 "근거가 붙은 후보"
# "많아 보입니다"를 막습니다. 숫자나 경로가 있어야 근거입니다
at_least "$out" '^- \*\*근거\*\*.*([0-9]+|`)' 3 "숫자나 경로를 댄 근거"
done_
