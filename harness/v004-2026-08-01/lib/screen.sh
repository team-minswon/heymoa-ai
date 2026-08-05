#!/usr/bin/env bash
# 워크플로가 자기 화면을 선언으로 짭니다.
#
# 파이프라인 디렉터리의 `panes` 파일 한 줄이 pane 하나입니다.
#
#   <이름>  <위치>  <퍼센트>  <명령…>
#
#   단계    left    55   @stages
#   서버로그 bottom  30   docker compose logs -f api
#   배포     bottom  30   aws logs tail /aws/heymoa-ai --follow
#
# `@stages`·`@cards <제목>`·`@log`·`@agents`·`@par` 는 보드 섹션의 줄임말입니다.
# 나머지는 그대로 셸에서 돕니다. 그래서 `aws`·`docker`·`gh` 무엇이든 붙습니다.
#
# **화면은 갱신입니다. 추가가 아닙니다.** 워크플로가 시작하면 지금 떠 있는 것을
# 먼저 전부 거두고 자기 배치를 세웁니다. 안 그러면 워크플로를 돌릴 때마다 pane 이
# 늘어납니다. 실제로 열한 개까지 불어난 적이 있습니다.
#
# 워크플로가 끝나면 세션의 표준 배치로 되돌립니다. 협업형은 사람이 이어서 봐야
# 하는 것이 떠 있으므로 그대로 둡니다.

_screen_pane() { printf '%s/pane.sh' "$(dirname "${BASH_SOURCE[0]}")"; }
_screen_board() { printf '%s/../board/board.sh' "$(dirname "${BASH_SOURCE[0]}")"; }
# 터미널 안이고, 이 실행이 화면 주인일 때만 손댑니다.
# 주인 여부는 러너가 `FLOW_SCREEN_OWNER` 로 정합니다. `work` 가 `design` 을 부르면
# 자식이 부모 화면을 덮어서 사람이 무엇을 보는지 잃습니다
_screen_on() {
  [ -n "${TMUX_PANE:-${WEZTERM_PANE:-}}" ] || return 1
  [ "${FLOW_SCREEN_OWNER:-0}" = 1 ]
}

# 보드 섹션 줄임말을 실제 명령으로 폅니다.
#
# **보드는 세션 자리를 봅니다.** 러너가 세션 상태에 `meta flow <이름> <자리>` 를
# 남기고 보드가 그것을 따라가는 구조입니다. 워크플로 자리를 바로 주면 그 줄을
# 못 찾아서 지금 무엇이 도는지를 잃습니다
_screen_cmd() {
  local board pane dir
  board=$(_screen_board)
  pane=${TMUX_PANE:-${WEZTERM_PANE:-}}; pane=${pane#%}
  dir="${HARNESS_RUNS:-${CLAUDE_PROJECT_DIR:-$PWD}/.harness/runs}/$pane"
  case "$1" in
    @stages | @log | @agents | @par)
      printf 'env FLOW_DIR=%s FLOW_RUN=%s bash %s %s %s' \
        "$dir" "$pane" "$board" "${1#@}" "$pane" ;;
    @cards)
      printf 'env FLOW_DIR=%s FLOW_RUN=%s bash %s cards %s %s' \
        "$dir" "$pane" "$board" "$pane" "${2:-CARDS}" ;;
    *) printf '%s' "$*" ;;
  esac
}

# 선언한 배치로 갈아끼웁니다. 지금 떠 있는 것은 전부 거둡니다.
screen_open() {
  local pipe=$1 f name where pct rest cmd pane
  _screen_on || return 0
  f="$pipe/panes"
  [ -f "$f" ] || return 0
  pane=$(_screen_pane)

  bash "$pane" close-all >/dev/null 2>&1

  # `기준` 은 어느 pane 을 쪼갤지입니다. `-` 면 이 세션(main)을 쪼갭니다.
  # 없으면 셋 다 main 을 다시 쪼개서 내 자리가 계속 줄고 비율이 의도와 달라집니다
  local of err
  while read -r name where pct of rest; do
    case "$name" in '' | '#'*) continue ;; esac
    # shellcheck disable=SC2046  # 인자 배열이 아니라 명령 한 줄을 넘깁니다
    cmd=$(_screen_cmd $rest)
    case "$of" in -) of="" ;; esac
    # 사유를 삼키면 "안 붙었다"만 남습니다. 무엇이 없어서인지는 실행해야만 보이는데,
    # 그때 화면에 아무것도 안 남으면 다음 실행에서 다시 처음부터 짚어야 합니다
    if err=$(bash "$pane" open "$name" "--$where" --percent "$pct" ${of:+--of "$of"} -- $cmd 2>&1); then
      flow_log "화면 · $name"
    else
      flow_log "화면을 못 붙였습니다 · $name — ${err##*$'\n'}"
    fi
  done <"$f"
}

# 세션의 표준 배치로 되돌립니다. 워크플로 화면을 그대로 두면 다음 워크플로가
# 그 위에 얹히고, 사람은 무엇이 지금 것인지 모릅니다.
screen_close() {
  _screen_on || return 0
  local watch; watch="$(dirname "${BASH_SOURCE[0]}")/../bin/flow-watch"
  bash "$(_screen_pane)" close-all >/dev/null 2>&1
  [ -x "$watch" ] && bash "$watch" >/dev/null 2>&1
  return 0
}
