#!/usr/bin/env bash
# 터미널에 신호를 보냅니다. 상태가 바뀌었다는 것만 알리고 값은 안 실어 보냅니다.
# 보드 pane 은 이 신호를 받고 상태 파일을 다시 읽습니다.
#
# 터미널이 없으면(cron·CI·파이프) 전부 조용히 지나갑니다.


# 출력 대상: stdout 이 tty 면 그쪽, 아니면 /dev/tty.
# 리다이렉션 실패는 명령 실행 전에 나므로 `2>/dev/null` 이 안 먹는다.
# 서브셸로 감싸야 tty 가 없는 환경(cron·CI·파이프)에서 조용히 지나간다.
_flow_out() {
  if [ -t 1 ]; then
    printf '%s' "$1"
  else
    (printf '%s' "$1" >/dev/tty) 2>/dev/null || true
  fi
}

# tmux / screen passthrough.
_flow_wrap() {
  local inner=$1
  if [ -n "${TMUX:-}" ]; then
    printf '\033Ptmux;%s\033\\' "${inner//$'\033'/$'\033\033'}"
  elif [ "${TERM:-}" != "${TERM#screen}" ]; then
    printf '\033P%s\033\\' "$inner"
  else
    printf '%s' "$inner"
  fi
}

# "바뀌었다" 신호. 값이 아니라 인터럽트다 — 플러그인은 이걸 받고 파일을 읽는다.
_flow_tick() {
  command -v base64 >/dev/null 2>&1 || return 0
  local payload seq
  payload=$(printf '%s:%s' "$FLOW_RUN" "$(_flow_now)" | base64 | tr -d '\n')
  seq=$(printf '\033]1337;SetUserVar=flow_tick=%s\007' "$payload")
  _flow_out "$(_flow_wrap "$seq")"
}

# 기존 줄은 제자리에서 바꾼다. 지우고 끝에 붙이면 단계가 정의 순서가 아니라
# 갱신 순서로 늘어서서 보드가 뒤죽박죽이 된다.
