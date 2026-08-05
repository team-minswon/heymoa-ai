#!/usr/bin/env bash
# 하네스 셸 함수의 공개 진입점입니다. 단계 스크립트와 hook 이 이 파일 하나만 source 합니다.
#
#   flow_log <메시지>          진행 로그
#   flow_actor <이름> <상태>   지금 붙어 있는 것
#   flow_goto <단계>           런타임 분기. 선언된 on_ok·on_fail 을 덮는다
#   flow_note <메모>           지금 단계에 붙는 짧은 메모
#   flow_gate <물음> [선택지…] 사람을 부른다
#
# 안쪽은 넷으로 갈라 둡니다. 바뀌는 이유가 서로 다릅니다.
#
#   term.sh    터미널 신호. 상태가 바뀌었다는 것만 알린다
#   state.sh   상태 파일 읽고 쓰기
#   stages.sh  파이프라인 정의 읽기
#   gate.sh    사람을 부르고 답을 받기

#   flow_issue_title <본문 파일>   첫 줄 `APP-320 [Todo] 제목` 에서 제목만
flow_issue_title() {
  [ -f "${1:-}" ] || return 0
  head -1 "$1" | sed -E 's/^[A-Za-z]+-[0-9]+ *(\[[^]]*\] *)?//'
}

#   flow_fetch_issue <이슈키> <출력 파일>   매번 새로 받습니다
# 캐시는 Done 된 이슈를 Todo 로 보이게 하고, 본문이 없으면 엉뚱한 설계가 완주합니다
flow_fetch_issue() {
  local issue=$1 out=$2 err="$2.err"
  if ! uv run python -m scripts.linear show "$issue" >"$out" 2>"$err"; then
    rm -f "$out"
    # 원인을 뭉개지 않습니다. 키가 없는 것과 이슈가 없는 것은 고치는 법이 다릅니다
    flow_log "이슈 본문을 못 받았습니다 — $(tail -1 "$err" 2>/dev/null | tail -c 120)"
    tail -3 "$err" >&2   # 파이썬 예외는 마지막 줄이 원인입니다
    return 1
  fi
  [ -s "$out" ] || { rm -f "$out"; flow_log "이슈 본문이 비었습니다"; return 1; }
  flow_log "본문을 받았습니다 — $(flow_issue_title "$out")"
}

_flow_lib="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=term.sh
source "$_flow_lib/term.sh"
# shellcheck source=state.sh
source "$_flow_lib/state.sh"
# shellcheck source=stages.sh
source "$_flow_lib/stages.sh"
# shellcheck source=gate.sh
source "$_flow_lib/gate.sh"
unset _flow_lib
