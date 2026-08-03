#!/usr/bin/env bash
# triager가 냈다고 할 수 있는 조건.
# 무엇을 했는지가 아니라 **판단을 남겼는지**를 봅니다. 그대로 가는 것도 판단입니다.
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/assert.sh"

issue="${1:?이슈키가 필요합니다}"
out="${WF_WORK:-.harness/runs/adhoc}/triager/report.md"

have_file "$out" "보고"
[ -f "$out" ] || { done_; exit; }

# 넷 중 하나를 골랐어야 합니다
if grep -qE '(그대로|쪼갬|합침|닫음|본문 수정)' "$out"; then
  ok "갈래를 골랐습니다"
else
  bad "무엇으로 갈랐는지가 없습니다 (그대로·쪼갬·합침·닫음·본문 수정)"
fi

# 브랜치와 폴더 이름이 이것으로 정해집니다. 한글 제목에서는 기계가 못 만듭니다.
# 맨 위가 아니라 첫 헤딩을 봅니다 — 앞에 인사말 한 줄이 붙었다고 조사를 다시 시키지 않습니다
if grep -m1 -E '^# ' "$out" | grep -qE '^# [a-z0-9]+(-[a-z0-9]+)*$'; then
  ok "영문 slug"
else
  bad "첫 헤딩이 '# <영문-slug>' 가 아닙니다"
fi

# 대조한 근거가 있어야 합니다. "확인했습니다"는 근거가 아닙니다
at_least "$out" '`[a-zA-Z0-9_./-]+`' 2 "짚은 경로나 명령"
done_
