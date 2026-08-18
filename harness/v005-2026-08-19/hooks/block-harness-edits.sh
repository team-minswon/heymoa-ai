#!/usr/bin/env bash
# 직군이 하네스를 편집하거나 과금되는 eval 을 돌리지 못하게 막습니다 —
# 프롬프트 지시가 아니라 강제입니다.
#
# 직군인지는 hook 페이로드의 `agent_type` 이 말합니다. 사람과 대화하는 세션은
# 그 필드가 비어서 안 걸리고, 그래서 이 훅 자신을 고치는 것도 막히지 않습니다.
#
# 실제로 한 직군이 자기 판정기를 고친 적이 있습니다. 고친 내용이 맞았지만,
# 맞았다는 것과 규칙이 지켜졌다는 것은 다릅니다.
#
# PreToolUse(Write|Edit|Bash)로 걸립니다. 종료 코드 2 = 도구 호출 차단, stderr 가 이유입니다.
set -uo pipefail

payload=$(cat)

# 구분자가 공백류(탭·스페이스)면 빈 칸이 뭉개져서 뒤 필드가 앞으로 밀립니다
IFS=$'\x1f' read -r agent cmd path < <(printf '%s' "$payload" | python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    sys.exit(0)
ti = d.get("tool_input") or {}
# 줄바꿈을 지웁니다. 한 줄 세 칸이 이 아래의 계약입니다
clean = lambda v: " ".join(str(v or "").split())
print("\x1f".join(clean(x) for x in (d.get("agent_type"), ti.get("command"), ti.get("file_path"))))
' 2>/dev/null) || exit 0

[ -n "${agent:-}" ] || exit 0

# **eval 은 직군이 안 돌립니다.** 과금되고 실행 시간이 들쭉날쭉해서 한 판의 비용을
# 예측할 수 없게 만듭니다. `not eval` 은 기본값을 지키는 쪽이라 통과시킵니다
case "$cmd" in
  *pytest*eval*)
    case "$cmd" in
      *"not eval"*) ;;
      *)
        echo "eval 은 직군이 돌리지 않습니다: ${cmd:0:60}" >&2
        echo "과금되고 시간이 들쭉날쭉합니다. 필요하면 보고에 적으세요. 사람이 돌립니다." >&2
        exit 2 ;;
    esac ;;
esac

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
