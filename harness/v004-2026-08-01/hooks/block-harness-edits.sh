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

if [ -n "${HARNESS_AGENT:-}" ]; then
  cmd=$(printf '%s' "$payload" | python3 -c '
import json, sys
try: print(json.load(sys.stdin).get("tool_input", {}).get("command", ""))
except Exception: pass
' 2>/dev/null)

  # **eval 은 직군이 안 돌립니다.** 과금되고 실행 시간이 들쭉날쭉해서 한 판의
  # 비용을 예측할 수 없게 만듭니다. 필요하면 보고에 적고 사람이 돌립니다.
  # `not eval` 은 기본값을 지키는 쪽이라 통과시킵니다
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

  # 읽기만 하는 직군이 테스트나 빌드를 돌리면 시간이 통째로 날아갑니다.
  # 반박을 증명하려고 전체 스위트를 커버리지까지 켜고 돌린 적이 있습니다.
  # git 과 grep 은 값이 싸니 막지 않습니다
  if [ "${HARNESS_READONLY:-}" = 1 ]; then
    case "$cmd" in
      *pytest* | *"--cov"* | *"uv run mypy"* | *lint-imports* | *"ruff check"*)
        echo "이 직군은 검사를 돌리지 않습니다: ${cmd:0:60}" >&2
        echo "판정은 마지막 단계가 한 번만 합니다. 근거는 읽은 파일과 줄로 대세요." >&2
        exit 2 ;;
    esac
  fi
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
# 원장은 쌓이는 기록이라 직군이 씁니다. 하네스 규칙이 아닙니다
harness/findings-ledger.md | harness/gates-ledger.tsv | harness/metrics.tsv) exit 0 ;;
esac

case "$rel" in
harness/* | .claude/* | .codex/* | CLAUDE.md | AGENTS.md)
    echo "하네스 파일은 직군이 편집할 수 없습니다: $rel" >&2
    echo "하네스는 사람이 승인해야 바뀝니다. 고치지 말고 보고하세요." >&2
    exit 2
    ;;
esac

exit 0
