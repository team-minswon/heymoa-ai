#!/usr/bin/env bash
# 지금 이 세션이 무엇을 하는지 옆 pane에 띄웁니다. 개발 중에 보려는 것이고
# 하네스 동작에는 관여하지 않습니다 — 상태 파일을 읽기만 합니다.
#
#   scripts/wf-watch.sh          옆에 붙인다 (agents 위, log 아래)
#   scripts/wf-watch.sh --off    붙인 pane을 거둔다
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
board="$root/scripts/wf-board.sh"
marker="$WF_DIR/.watch"

kill_old() {
  [ -f "$marker" ] || return 0
  while read -r kind id; do
    case "$kind" in
      wez) wezterm cli kill-pane --pane-id "$id" 2>/dev/null ;;
      tmux) tmux kill-pane -t "$id" 2>/dev/null ;;
    esac
  done <"$marker"
  rm -f "$marker"
}

kill_old
[ "${1:-}" = "--off" ] && { echo "거뒀습니다."; exit 0; }

sec() { printf 'env WF_DIR=%q WF_RUN=%q bash %q %s %q' "$WF_DIR" "$run" "$board" "$1" "$run"; }

if [ -n "${TMUX:-}" ]; then
  a=$(tmux split-window -t "$TMUX_PANE" -h -p 38 -P -F '#{pane_id}' -c "$root" "$(sec agents)")
  l=$(tmux split-window -t "$a" -v -p 62 -P -F '#{pane_id}' -c "$root" "$(sec log)")
  printf 'tmux %s\ntmux %s\n' "$a" "$l" >"$marker"
  tmux select-pane -t "$TMUX_PANE"
elif command -v wezterm >/dev/null 2>&1 && [ -n "${WEZTERM_PANE:-}" ]; then
  # shellcheck disable=SC2046  # 인자 배열이 아니라 명령 한 줄을 넘깁니다
  a=$(wezterm cli split-pane --pane-id "$WEZTERM_PANE" --right --percent 38 -- \
        env WF_DIR="$WF_DIR" WF_RUN="$run" bash "$board" agents "$run")
  l=$(wezterm cli split-pane --pane-id "$a" --bottom --percent 62 -- \
        env WF_DIR="$WF_DIR" WF_RUN="$run" bash "$board" log "$run")
  printf 'wez %s\nwez %s\n' "$a" "$l" >"$marker"
  wezterm cli activate-pane --pane-id "$WEZTERM_PANE" 2>/dev/null
else
  echo "tmux도 wezterm도 아닙니다. 상태 파일을 직접 보세요: $WF_DIR/$run.log" >&2
  exit 1
fi

echo "붙였습니다 — $WF_DIR/$run.{state,log}"
