#!/usr/bin/env bash
# wf 상태판. pane 하나가 한 섹션을 그린다.
#
#   board.sh stages     단계 진행 (분기·게이트 포함)
#   board.sh menu       돌릴 수 있는 워크플로 목록 (놀고 있을 때 stages 가 이걸로 바뀐다)
#   board.sh actors     지금 붙어 있는 것들
#   board.sh log        진행 로그
#   board.sh all        셋을 한 pane 에
#
# 상태 파일만 읽는다 — 누가 무엇을 돌리는지 모른다.
#   $WF_DIR/$WF_RUN.state   지금 어떤가
#   $WF_DIR/$WF_RUN.log     무슨 일이 있었나

set -u
MODE="${1:-all}"
WF_DIR="${WF_DIR:-${TMPDIR:-/tmp}/wf}"
WF_RUN="${2:-${WF_RUN:-}}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

_board_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=style.sh
source "$_board_dir/style.sh"
# shellcheck source=sections.sh
source "$_board_dir/sections.sh"

resize() { ROWS=$(tput lines 2>/dev/null || echo 24); }
resize
trap resize WINCH

# 세션이 워크플로를 돌리고 있으면 그쪽으로 따라간다.
# hook은 pane 단위로, 러너는 이름 단위로 상태를 써서 자리가 갈리는데,
# 러너가 세션 상태에 `meta wf <이름> <디렉터리>` 한 줄을 남겨 둔다.
# stages 는 그 줄을 따라가고 나머지 섹션은 세션 자리를 그대로 본다.
follow_wf() {
  local f=$WF_DIR/$1.state line
  [ -f "$f" ] || return 1
  line=$(awk -F'\t' '$1=="meta" && $2=="wf"{print $3"\t"$4; exit}' "$f" 2>/dev/null)
  [ -n "$line" ] || return 1
  printf '%s' "$line"
}

# 실행 이름을 안 주면 가장 최근에 갱신된 것을 따라간다.
# (한 상태 디렉터리에 파이프라인 여러 개가 동시에 돌 수 있다)
find_run() {
  [ -n "$WF_RUN" ] && { printf '%s' "$WF_RUN"; return; }
  local newest="" f b
  for f in "$WF_DIR"/*.state; do
    [ -e "$f" ] || continue
    if [ -z "$newest" ] || [ "$f" -nt "$newest" ]; then newest=$f; fi
  done
  [ -n "$newest" ] || return 0
  b=${newest##*/}
  printf '%s' "${b%.state}"
}

# --- 루프 ------------------------------------------------------------------

while :; do
  frame=$(((frame + 1) % 10))
  sp="${SPIN[$frame]}"
  run=$(find_run)
  f="$WF_DIR/$run.state"

  # 워크플로가 도는 중이면 단계는 그쪽 파일에서 읽는다
  sf=$f
  if link=$(follow_wf "$run"); then
    sf="${link#*$'\t'}/${link%%$'\t'*}.state"
    [ -f "$sf" ] || sf=$f
  fi

  out="${EL}"$'\n'
  if [ -z "$run" ]; then
    out+="  ${DIM}대기 중…${N}${EL}"$'\n'
  else
    case "$MODE" in
      menu) out+=$(sec_menu) ;;
      cards) out+=$(sec_cards "$f" "${3:-CARDS}") ;;
      stages) out+=$(sec_stages "$sf") ;;
      actors | agents) out+=$(sec_actors "$f") ;;
      log) out+=$(sec_log "$run") ;;
      all)
        out+=$(sec_stages "$sf")
        out+="${EL}"$'\n'
        out+=$(sec_actors "$f")
        out+=$(sec_links "$f")
        ;;
      *) out+="  usage: board.sh [stages|menu|cards|actors|log|all] [실행이름]" ;;
    esac
  fi

  printf '%s%s\n\033[J' "$HOME_" "$out"
  sleep 0.12
done
