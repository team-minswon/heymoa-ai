#!/usr/bin/env bash
# 하네스 셸 함수의 공개 진입점입니다. 단계 스크립트와 hook 이 이 파일 하나만 source 합니다.
#
#   wf_log <메시지>          진행 로그
#   wf_actor <이름> <상태>   지금 붙어 있는 것
#   wf_goto <단계>           런타임 분기. 선언된 on_ok·on_fail 을 덮는다
#   wf_note <메모>           지금 단계에 붙는 짧은 메모
#   wf_gate <물음> [선택지…] 사람을 부른다
#
# 안쪽은 넷으로 갈라 둡니다. 바뀌는 이유가 서로 다릅니다.
#
#   term.sh    터미널 신호. 상태가 바뀌었다는 것만 알린다
#   state.sh   상태 파일 읽고 쓰기
#   stages.sh  파이프라인 정의 읽기
#   gate.sh    사람을 부르고 답을 받기

# 이슈 본문의 첫 줄에서 제목만 뽑습니다. `linear.py show` 가 내는 모양이
# `APP-320 [Todo] 제목` 이라 키와 상태를 걷어냅니다.
#   wf_issue_title <본문 파일>
wf_issue_title() {
  [ -f "${1:-}" ] || return 0
  head -1 "$1" | sed -E 's/^[A-Za-z]+-[0-9]+ *(\[[^]]*\] *)?//'
}

_wf_lib="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=term.sh
source "$_wf_lib/term.sh"
# shellcheck source=state.sh
source "$_wf_lib/state.sh"
# shellcheck source=stages.sh
source "$_wf_lib/stages.sh"
# shellcheck source=gate.sh
source "$_wf_lib/gate.sh"
unset _wf_lib
