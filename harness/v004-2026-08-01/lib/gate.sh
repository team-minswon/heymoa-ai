#!/usr/bin/env bash
# 게이트에서 사람을 부르고 답을 받습니다.
#
# 게이트는 켜고 끄는 플래그가 아니라 **누가 판정하나**입니다. 계약은 `run.sh` 머리에
# 있습니다. 여기는 상태에 물음을 걸고 답을 받아 두는 일만 합니다.

flow_gate() {
  local stage="${FLOW_STAGE:-gate}"
  local reason="${1:-사람 확인이 필요합니다}" opts=""
  [ $# -gt 0 ] && shift
  if [ $# -gt 0 ]; then
    opts=$(printf '%s|' "$@")
    opts=${opts%|}
  fi
  _flow_put gate "$stage" "$reason" "$opts"
  _flow_put stage "$stage" gate 0
  _flow_put meta status gate
  _flow_put meta stage "$stage"
  flow_log "⏸ $stage — $reason"
  # 물음이 섰다는 것을 사람에게 알립니다. 로그만 남기면 화면을 보고 있어야 압니다
  _flow_notify "$reason"
}

# 게이트에 답을 넣는다. 상태 정리는 러너가 한다 — 승인 경로가 여럿이어도
# 뒷정리가 한 곳이어야 어긋나지 않는다.
#   flow_gate_pass [실행이름] [답]   실행이름을 생략하면 게이트가 걸린 것을 찾는다
# 답은 판정자에게 `FLOW_ANSWER` 로 돌아간다. 비우면 그냥 통과다.
flow_gate_pass() {
  local run="${1:-}" answer="${2:-}"
  if [ -z "$run" ]; then
    local f b
    for f in "$FLOW_DIR"/*.state; do
      [ -e "$f" ] || continue
      if grep -q '^gate	' "$f" 2>/dev/null; then
        b=${f##*/}
        run=${b%.state}
        break
      fi
    done
  fi
  [ -n "$run" ] || { echo "대기 중인 게이트가 없습니다." >&2; return 1; }
  printf '%s' "$answer" >"$FLOW_DIR/$run.pass" 2>/dev/null
  echo "답했습니다: $run${answer:+ — $answer}"
}

# flow_log <메시지>  — 사람이 읽는 진행 기록.
# 상태는 "지금 어떤가"고 로그는 "무슨 일이 있었나"다. 단계 갱신마다 자동으로
# 남기지 않는다 — 초 단위로 갱신되면 로그가 폭주한다.
