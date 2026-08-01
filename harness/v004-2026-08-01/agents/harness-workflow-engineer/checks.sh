#!/usr/bin/env bash
# harness-workflow-engineer가 냈다고 할 수 있는 조건. 안 짚은 것도 봤다는 흔적이 있어야 합니다.
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/assert.sh"

out="${WF_WORK:-.harness/runs/adhoc}/harness-workflow-engineer/review.md"
have_file "$out" "review.md"
[ -f "$out" ] || { done_; exit; }

have_section "$out" "짚은 것"
have_section "$out" "문제 없는 것"
at_least "$out" '^[^#[:space:]]' 2 "본문 줄"
done_
