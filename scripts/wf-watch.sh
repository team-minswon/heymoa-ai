#!/usr/bin/env bash
# 지금 이 세션이 무엇을 하는지 옆 pane에 띄웁니다. 개발 중에 보려는 것이고
# 하네스 동작에는 관여하지 않습니다 — 상태 파일을 읽기만 합니다.
#
#   scripts/wf-watch.sh          표준 셋을 붙인다
#   scripts/wf-watch.sh --off    붙인 것을 거둔다
#
#   ┌──────────┬──────────┬────────┐
#   │          │ PIPELINE │ AGENTS │
#   │   대화   ├──────────┴────────┤
#   │          │        LOG        │
#   └──────────┴───────────────────┘
#
# pane 하나를 더 붙이거나 갈아끼우려면 `wf-pane.sh`를 직접 씁니다. 여기는
# 매번 같은 셋이고, 작업에 맞춘 구성은 그때그때 다릅니다.
#
# 기록하는 쪽은 `harness/v004-*/hooks/record.sh`입니다. 이 스크립트가 없어도
# 기록은 그대로 쌓입니다.

set -uo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# record.sh와 같은 규칙으로 실행을 가릅니다. 다르면 빈 화면을 봅니다
run="${TMUX_PANE:-${WEZTERM_PANE:-}}"
run="${run#%}"
[ -n "$run" ] || { echo "터미널 pane 밖입니다. tmux나 wezterm 안에서 실행하세요." >&2; exit 1; }

export WF_DIR="$root/.harness/runs/$run"
pane="$root/scripts/wf-pane.sh"
board="$root/scripts/wf-board.sh"

if [ "${1:-}" = "--off" ]; then
  bash "$pane" close-all
  exit 0
fi

sec() { printf '%s' "env WF_DIR=$WF_DIR WF_RUN=$run bash $board $1 $run"; }

# 하나씩 갈아끼우면 닫는 도중의 배치를 기준으로 비율이 잡힙니다. 빈 화면에서 시작합니다
# (강제 종료로 SessionEnd 를 놓친 떠돌이도 close-all 이 같이 줍습니다)
bash "$pane" close-all >/dev/null

bash "$pane" open agents --right --percent 46 -- $(sec agents) >/dev/null || exit 1
bash "$pane" open log --bottom --percent 55 --of agents -- $(sec log) >/dev/null
bash "$pane" open pipeline --left --percent 55 --of agents -- $(sec stages) >/dev/null

echo "붙였습니다 — $WF_DIR/$run.{state,log}"
