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
# ponytail: **셸 명령 판정에는 천장이 있습니다.** Bash 를 가진 직군이 마음먹으면
# 이 훅은 못 막습니다 — 리뷰 여덟 회차 중 넷이 여기서 새는 길을 찾았습니다
# (`git restore` · `python write_text` · `cat > … <<EOF` · `-o addopts=`).
# 여기는 실수와 무심코를 막는 울타리이고, **진짜 관문은 PR diff 를 사람이 보는 것**입니다.
# 이 천장이 문제가 되면 다음 수는 직군의 `tools` 에서 Bash 를 빼는 것입니다.
#
# PreToolUse(Write|Edit|Bash)로 걸립니다. 종료 코드 2 = 도구 호출 차단, stderr 가 이유입니다.
set -uo pipefail

payload=$(cat)

# 경로는 여기서 정규화합니다 — `../heymoa-ai/harness/x` 가 셸 패턴만으로는 안 걸립니다.
# 구분자가 공백류(탭·스페이스)면 빈 칸이 뭉개져서 뒤 필드가 앞으로 밀립니다
IFS=$'\x1f' read -r agent cmd rel < <(printf '%s' "$payload" | python3 -c '
import json, os, sys
try:
    d = json.load(sys.stdin)
except Exception:
    sys.exit(0)
ti = d.get("tool_input") or {}
clean = lambda v: " ".join(str(v or "").split())

rel = ""
if p := ti.get("file_path"):
    root = os.path.realpath(os.getcwd())
    rel = os.path.relpath(os.path.realpath(str(p)), root)

print("\x1f".join(clean(x) for x in (d.get("agent_type"), ti.get("command"), rel)))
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
# `addopts` 의 기본값(`not eval`)을 걷어내는 길이 셋입니다 — `-m` 을 직접 주기,
# `-o addopts=`, `--override-ini`. 셋 다 막고 `tests/evaluation` 을 직접 가리키는 것도 막습니다
case "$cmd" in
  *pytest*)
    case "$cmd" in
      *addopts* | *--override-ini* | *tests/evaluation*)
        deny "eval 은 직군이 돌리지 않습니다: ${cmd:0:60}" \
             "과금되고 시간이 들쭉날쭉합니다. 필요하면 보고에 적으세요. 사람이 돌립니다." ;;
    esac
    case "$cmd" in
      *" -m"*)
        ok=1
        case "$cmd" in *"not eval"*) ;; *) ok=0 ;; esac
        case "${cmd//not eval/}" in *eval*) ok=0 ;; esac
        [ "$ok" -eq 1 ] || deny \
          "직접 준 -m 에는 not eval 을 같이 적습니다: ${cmd:0:60}" \
          "기본값이 대체돼서 과금되는 eval 이 같이 돕니다. 필요하면 보고에 적으세요. 사람이 돌립니다." ;;
    esac ;;
esac

# Bash 로 쓰는 것도 막습니다. `file_path` 만 보면 `printf x > harness/...` 가 그냥 지나갑니다.
#
# **읽기를 허용하고 나머지를 막습니다.** 쓰는 낱말을 모아 막던 때는 `git restore` 와
# `python3 -c "...write_text(...)"` 가 차례로 새어 나갔습니다. 쓰는 방법은 셀 수 없고
# 읽는 방법은 셀 수 있습니다.
#
# 허용한 명령이어도 리다이렉트가 있으면 막습니다 — `cat > harness/x <<EOF` 가 그 자리입니다.
#
# `find` 는 여기 없습니다. `-delete` · `-exec` 가 있어서 읽기 명령이 아닙니다.
# 커밋과 PR 은 워킹 트리를 안 바꾸므로 통과시킵니다 — 안 그러면
# `git commit -m "…harness/v005…"` 처럼 **경로를 말만 하는 명령**이 막힙니다
# 경로 패턴에 슬래시를 요구하지 않습니다 — `find .claude -exec rm {} \;` 이 그것 때문에 샜습니다
case "$cmd" in
  *harness* | *.claude* | *.codex* | *CLAUDE.md* | *AGENTS.md*)
    reads=0
    case "$cmd" in
      cat\ * | grep\ * | rg\ * | ls\ * | head\ * | tail\ * | wc\ * | diff\ * \
      | git\ diff* | git\ log* | git\ show* | git\ status* | git\ blame* | git\ grep* \
      | git\ add* | git\ commit* | git\ push* | git\ fetch* | git\ branch* \
      | gh\ * | codex\ *) reads=1 ;;
    esac
    # stderr 를 버리는 것은 쓰기가 아닙니다. 안 걷어내면 `grep … 2>/dev/null` 이 막힙니다
    plain=$cmd
    for r in '2>&1' '&>>' '2>>' '>&2' '2>' '&>'; do plain=${plain//"$r"/}; done
    case "$plain" in *">"*) reads=0 ;; esac
    [ "$reads" -eq 1 ] || deny "하네스 파일은 직군이 Bash 로도 못 바꿉니다: ${cmd:0:60}" \
                               "읽기(cat·grep·git diff …)만 됩니다. 고치지 말고 보고하세요."
    ;;
esac

[ -n "$rel" ] || exit 0

case "$rel" in
harness/* | .claude/* | .codex/* | CLAUDE.md | AGENTS.md)
    deny "하네스 파일은 직군이 편집할 수 없습니다: $rel" \
         "하네스는 사람이 승인해야 바뀝니다. 고치지 말고 보고하세요." ;;
esac

exit 0
