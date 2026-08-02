#!/usr/bin/env bash
# docs-engineer가 냈다고 할 수 있는 조건.
# 문서를 몇 줄 고쳤는지가 아니라, 구조가 바뀌었는데 문서가 안 바뀐 자리가 없는지 봅니다.
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/assert.sh"

issue="${1:?이슈키가 필요합니다}"
base="${WF_BASE:-dev}"
changed() { git diff --name-only "$base..HEAD" -- "$@" 2>/dev/null | wc -l | tr -d ' '; }

src=$(changed 'src/**')
docs=$(changed 'docs/**')

# 폴더가 생기거나 사라졌으면 배치 문서가 같이 바뀌어야 합니다
moved=$(git diff --name-status "$base..HEAD" -- 'src/**' 2>/dev/null |
  grep -cE '^(A|D|R)' || true)
if [ "$moved" -gt 0 ] && [ "$(changed 'docs/design/**')" -eq 0 ]; then
  bad "파일이 ${moved}개 생기거나 옮겨졌는데 docs/design/이 그대로입니다"
elif [ "$moved" -gt 0 ]; then
  ok "배치가 바뀌었고 docs/design/도 바뀜"
else
  ok "배치 변경 없음"
fi

if [ "$src" -gt 0 ] && [ "$docs" -eq 0 ]; then
  bad "코드가 ${src}개 바뀌었는데 문서가 하나도 안 바뀌었습니다"
else
  ok "코드 ${src}개 · 문서 ${docs}개"
fi

# 주석 처리된 코드를 남기지 않습니다
zombie=$(git diff -U0 "$base..HEAD" -- 'src/**' 2>/dev/null |
  grep -cE '^\+ *# *(def |class |return |if |for |import |from )' || true)
[ "$zombie" -eq 0 ] && ok "주석 처리된 코드 없음" || bad "주석 처리된 코드가 ${zombie}줄 있습니다"

if uv run pytest -q tests/unit/rules >/dev/null 2>&1; then
  ok "규칙 검사 통과"
else
  bad "규칙 검사가 실패합니다 (문서 색인·배치 표를 보세요)"
fi
no_harness_edits "$base"
done_
