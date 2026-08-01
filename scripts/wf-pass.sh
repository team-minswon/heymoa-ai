#!/usr/bin/env bash
# 게이트에 답을 넣습니다.
#
#   scripts/wf-pass.sh            그냥 통과
#   scripts/wf-pass.sh "A안"      골라서 답
#
# attended 모드에서 사람의 입력 통로입니다. pane은 읽기 전용이라 물음만 뜨고,
# 답은 사람이 대화창에서 말하면 여기로 옮깁니다.
#
# 인자 없이 부르면 지금 걸린 물음을 보여주고 그대로 통과시킵니다.

set -uo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
runs="${HARNESS_RUNS:-$root/.harness/runs}"

# 어느 실행이 걸려 있는지는 상태 파일이 안다. 세션 링크를 따라갈 필요가 없다
state=""
for f in "$runs"/*/*.state; do
  [ -e "$f" ] || continue
  grep -q '^gate	' "$f" 2>/dev/null && { state=$f; break; }
done
[ -n "$state" ] || { echo "대기 중인 게이트가 없습니다." >&2; exit 1; }

dir=$(dirname "$state")
base=${state##*/}
run=${base%.state}

IFS=$'\t' read -r _ stage question opts < <(grep -m1 '^gate	' "$state")
printf '%s\n' "$stage — $question"
[ -n "${opts:-}" ] && printf '  선택지: %s\n' "${opts//|/, }"

printf '%s' "${1:-}" >"$dir/$run.pass"
printf '답했습니다: %s\n' "${1:-통과}"
