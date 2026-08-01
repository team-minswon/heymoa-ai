#!/usr/bin/env bash
# 남은 P1·P2가 없나. 숫자가 곧 판정이라 사람이 읽고 셀 필요가 없습니다.
#
# 회차 예산은 3회입니다. 넘으면 사람에게 넘깁니다. 같은 자리가 세 번째면
# 패치가 아니라 설계를 고쳐야 한다는 신호입니다.
source "$WF_LIB"
d=$(ls -d "$PWD"/docs/issues/"$WF_ISSUE"-* 2>/dev/null | head -1)
rv="$d/review.md"
[ -f "$rv" ] || { wf_log "리뷰 기록이 없습니다"; exit 1; }

left=$(grep -oE '남은 P1·P2\*\*: *[0-9]+' "$rv" | tail -1 | grep -oE '[0-9]+$')
left=${left:-99}
rounds=$(grep -cE '^## 회차 [0-9]+' "$rv")

case "$WF_ANSWER" in
  "") ;;
  종료) exit 0 ;;
  "한 회차 더") wf_goto 10-review; exit 0 ;;
  *) exit 1 ;;
esac

if [ "$left" -eq 0 ]; then
  wf_log "남은 P1·P2가 없습니다 (${rounds}회차)"
  exit 0
fi
[ "$rounds" -lt 3 ] && { wf_goto 10-review; exit 0; }

wf_gate "회차 ${rounds}회를 돌았는데 P1·P2가 ${left}건 남았습니다. 예산을 넘었습니다" \
  "종료" "한 회차 더"
