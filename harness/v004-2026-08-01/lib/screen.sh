#!/usr/bin/env bash
# 워크플로가 자기 화면을 선언으로 짭니다.
#
# 파이프라인 디렉터리의 `panes` 파일 한 줄이 pane 하나입니다.
#
#   <이름>  <위치>  <퍼센트>  <명령…>
#
#   후보    left    55   @cards 후보
#   서버로그 bottom  30   docker compose logs -f api
#   배포     bottom  30   aws logs tail /aws/heymoa-ai --follow
#
# `@cards <제목>` 과 `@stages` 는 보드 섹션을 뜻하는 줄임말입니다.
# 나머지는 그대로 셸에서 돕니다. 그래서 `aws`·`docker`·`gh` 무엇이든 붙습니다.
#
# 명령이 없는 도구를 적으면 그 pane 만 안 뜹니다. 나머지는 그대로 돕니다.

_screen_file() { printf '%s/panes' "$1"; }

# 보드 섹션 줄임말을 실제 명령으로 폅니다
_screen_cmd() {
  local board="$1"; shift
  case "$1" in
    @cards) printf 'env WF_DIR=%s WF_RUN=%s bash %s cards %s %s' \
      "$WF_DIR" "$WF_RUN" "$board" "$WF_RUN" "${2:-CARDS}" ;;
    @stages) printf 'env WF_DIR=%s WF_RUN=%s bash %s stages %s' \
      "$WF_DIR" "$WF_RUN" "$board" "$WF_RUN" ;;
    @log) printf 'env WF_DIR=%s WF_RUN=%s bash %s log %s' \
      "$WF_DIR" "$WF_RUN" "$board" "$WF_RUN" ;;
    *) printf '%s' "$*" ;;
  esac
}

screen_open() {
  local pipe=$1 f pane board name where pct rest cmd
  f=$(_screen_file "$pipe")
  [ -f "$f" ] || return 0
  [ -n "${TMUX_PANE:-${WEZTERM_PANE:-}}" ] || return 0

  pane="$(dirname "${BASH_SOURCE[0]}")/pane.sh"
  board="$(dirname "${BASH_SOURCE[0]}")/../board/board.sh"

  while read -r name where pct rest; do
    case "$name" in '' | '#'*) continue ;; esac
    # shellcheck disable=SC2046  # 인자 배열이 아니라 명령 한 줄을 넘깁니다
    cmd=$(_screen_cmd "$board" $rest)
    if bash "$pane" open "$name" "--$where" --percent "$pct" -- $cmd >/dev/null 2>&1; then
      wf_log "화면 · $name"
    else
      wf_log "화면을 못 붙였습니다 · $name"
    fi
  done <"$f"
}

screen_close() {
  local pipe=$1 f name
  f=$(_screen_file "$pipe")
  [ -f "$f" ] || return 0
  while read -r name _; do
    case "$name" in '' | '#'*) continue ;; esac
    bash "$(dirname "${BASH_SOURCE[0]}")/pane.sh" close "$name" >/dev/null 2>&1
  done <"$f"
}
