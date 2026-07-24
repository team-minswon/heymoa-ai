#!/usr/bin/env bash
# 무인 워커가 하네스를 편집하지 못하게 막습니다 — 프롬프트 지시가 아니라 강제입니다.
#
# 워커만 막습니다. 판단 기준은 **cwd가 워커 worktree인가**입니다 —
# 드라이버가 워커를 `<repo부모>/harness-loop/<이슈>-try-NN`에 띄우기 때문입니다.
# 사람·orchestrator 세션은 메인 워크트리에서 돌아 이 훅에 걸리지 않습니다.
# (그래서 이 훅 자신을 고치는 PR도 막히지 않습니다.)
#
# PreToolUse(Write|Edit)로 걸립니다. 종료 코드 2 = 도구 호출 차단, stderr가 이유로 전달됩니다.
set -uo pipefail

payload=$(cat)

# 워커 worktree가 아니면 통과합니다
case "$PWD" in
*/harness-loop/*) ;;
*) exit 0 ;;
esac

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
    echo "하네스 파일은 워커가 편집할 수 없습니다: $rel" >&2
    echo "하네스 변경은 사람 승인 게이트를 지나는 별도 이슈입니다 — 고치지 말고 보고하세요." >&2
    exit 2
    ;;
esac

exit 0
