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

deny() {
  echo "$1" >&2
  echo "$2" >&2
  exit 2
}

# **eval 은 직군이 안 돌립니다.** 과금되고 실행 시간이 들쭉날쭉해서 한 판의 비용을
# 예측할 수 없게 만듭니다.
#
# `-m` 을 직접 주면 `addopts` 의 기본값이 통째로 대체돼서, `-m "not unit"` 처럼
# eval 이란 낱말이 없는 식도 과금되는 것을 수집합니다. 그래서 **`-m` 이 있으면
# `not eval` 을 요구**하고, `not eval` 을 지운 뒤에도 `eval` 이 남으면 막습니다
# (`-m 'eval or not eval'` 이 그 자리입니다)
case "$cmd" in
  *pytest*" -m"*)
    ok=1
    case "$cmd" in *"not eval"*) ;; *) ok=0 ;; esac
    case "${cmd//not eval/}" in *eval*) ok=0 ;; esac
    [ "$ok" -eq 1 ] || deny \
      "직접 준 -m 에는 not eval 을 같이 적습니다: ${cmd:0:60}" \
      "기본값이 대체돼서 과금되는 eval 이 같이 돕니다. 필요하면 보고에 적으세요. 사람이 돌립니다." ;;
esac

# Bash 로 쓰는 것도 막습니다. `file_path` 만 보면 `printf x > harness/...` 가 그냥 지나갑니다.
#
# **읽기를 허용하고 나머지를 막습니다.** 쓰는 낱말을 모아 막던 때는 `git restore` 와
# `python3 -c "...write_text(...)"` 가 차례로 새어 나갔습니다. 쓰는 방법은 셀 수 없고
# 읽는 방법은 셀 수 있습니다
case "$cmd" in
  *harness/* | *.claude/* | *.codex/* | *CLAUDE.md* | *AGENTS.md*)
    case "$cmd" in
      cat\ * | grep\ * | rg\ * | ls\ * | find\ * | head\ * | tail\ * | wc\ * | diff\ * \
      | git\ diff* | git\ log* | git\ show* | git\ status* | git\ blame* | git\ grep*) ;;
      *) deny "하네스 파일은 직군이 Bash 로도 못 바꿉니다: ${cmd:0:60}" \
              "읽기(cat·grep·git diff …)만 됩니다. 고치지 말고 보고하세요." ;;
    esac ;;
esac

[ -n "$path" ] || exit 0

# 레포 루트 기준 상대 경로로 정규화합니다
rel=${path#"$PWD"/}

case "$rel" in
harness/* | .claude/* | .codex/* | CLAUDE.md | AGENTS.md)
    deny "하네스 파일은 직군이 편집할 수 없습니다: $rel" \
         "하네스는 사람이 승인해야 바뀝니다. 고치지 말고 보고하세요." ;;
esac

exit 0
