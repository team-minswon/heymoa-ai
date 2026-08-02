#!/usr/bin/env bash
# 무인 직군이 하네스를 편집하지 못하게 막습니다 — 프롬프트 지시가 아니라 강제입니다.
#
# 판단 기준이 둘입니다.
#   cwd 가 격리 워크트리인가          v003 드라이버와 v004 `wf-par` 자리
#   `HARNESS_AGENT` 가 있는가         워크플로가 띄운 직군 세션
#
# 사람과 대화하는 세션은 메인에서 돌고 `HARNESS_AGENT` 도 없어서 안 걸립니다.
# (그래서 이 훅 자신을 고치는 것도 막히지 않습니다.)
#
# 실제로 `qa-engineer` 가 자기 판정기를 고친 적이 있습니다. 고친 내용이
# 맞았지만, 맞았다는 것과 규칙이 지켜졌다는 것은 다릅니다.
#
# PreToolUse(Write|Edit)로 걸립니다. 종료 코드 2 = 도구 호출 차단, stderr가 이유로 전달됩니다.
set -uo pipefail

payload=$(cat)

# 직군 세션이 아니고 격리 워크트리도 아니면 통과합니다
if [ -z "${HARNESS_AGENT:-}" ]; then
  case "$PWD" in
    */harness-loop/* | */.heymoa-trees/*) ;;
    *) exit 0 ;;
  esac
fi

path=$(printf '%s' "$payload" | python3 -c '
import json, sys
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(0)
print(data.get("tool_input", {}).get("file_path", ""))
' 2>/dev/null) || exit 0

[ -n "$path" ] || exit 0

# 레포 루트 기준 상대 경로로 정규화합니다
rel=${path#"$PWD"/}

case "$rel" in
harness/* | .claude/* | .codex/* | CLAUDE.md | AGENTS.md)
    echo "하네스 파일은 직군이 편집할 수 없습니다: $rel" >&2
    echo "하네스는 사람이 승인해야 바뀝니다. 고치지 말고 보고하세요." >&2
    exit 2
    ;;
esac

exit 0
