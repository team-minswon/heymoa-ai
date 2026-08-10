#!/usr/bin/env bash
# 게이트에서 판정자를 부르고 답을 받는 절차입니다.
#
# 게이트는 켜고 끄는 플래그가 아니라 **누가 판정하나**입니다. 계약은 `run.sh` 머리에
# 있습니다. `gate.sh` 는 상태에 물음을 거는 기본 동작이고, 여기는 그 위의 절차입니다.
#
#   run_gate <단계> <단계파일> <판정자>
#     0   통과. `GATE_NEXT` 가 비어 있지 않으면 그리로 건너뛴다
#     1   막힘

# 답을 받습니다. 사람이 있으면 기다리고 없으면 대신 고릅니다.
# 무인에서 그냥 통과시키면 게이트가 있으나 마나가 되고, 그냥 막으면 밤새 안 굴러갑니다.
_gate_answer() {
  local f q opts
  f=$(_flow_file)
  q=$(awk -F'\t' -v k="$1" '$1=="gate" && $2==k{print $3; exit}' "$f" 2>/dev/null)
  opts=$(awk -F'\t' -v k="$1" '$1=="gate" && $2==k{print $4; exit}' "$f" 2>/dev/null)
  [ "${FLOW_MODE:-attended}" = unattended ] && _decide "$q" "$opts" >"$FLOW_DIR/$FLOW_RUN.pass"
  # 답을 넣는 길은 여럿이고 전부 이 파일로 모입니다: `flow-answer` · `flow_gate_pass`
  #
  # **게이트는 시한 없이 기다립니다.** 사람이 답할 때까지 기다리는 것이 게이트의 일입니다.
  # 시한을 두는 것은 직군이 물을 때뿐이라(`bin/flow-ask`), 거기서만 이 값을 겁니다 —
  # 직군이 답 없이 매달리면 그 단계가 통째로 죽습니다
  local deadline=0
  [ -n "${FLOW_ASK_TIMEOUT:-}" ] && deadline=$((SECONDS + FLOW_ASK_TIMEOUT))
  while [ ! -e "$FLOW_DIR/$FLOW_RUN.pass" ]; do
    [ "$deadline" -gt 0 ] && [ "$SECONDS" -ge "$deadline" ] && break
    sleep 0.5
  done
  # 시한을 넘겨 답이 없으면 파일도 없습니다. 그냥 `cat` 하면 그 오류가 stderr 로
  # 새고, 부른 쪽은 그것을 답으로 읽습니다
  local ans=""
  [ -e "$FLOW_DIR/$FLOW_RUN.pass" ] && ans=$(cat "$FLOW_DIR/$FLOW_RUN.pass")
  rm -f "$FLOW_DIR/$FLOW_RUN.pass" 2>/dev/null
  _gate_ledger "$1" "$q" "$ans"
  printf '%s' "$ans"
}

# 누가 몇 번 답했는지는 지표입니다. `.harness/runs/` 는 gitignore 라 거기만 두면
# 다음 세션이 지난 값을 못 봅니다. 원장은 레포에 남깁니다.
_gate_ledger() {
  local f repo
  repo=$(git rev-parse --show-toplevel 2>/dev/null) || return 0
  f="$repo/harness/gates-ledger.tsv"
  [ -s "$f" ] || printf '날짜\t이슈\t워크플로\t단계\t모드\t답한이\t물음\t답\n' >"$f"
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
    "$(date +%Y-%m-%d)" "${FLOW_ISSUE:-none}" "$FLOW_RUN" "$1" "${FLOW_MODE:-attended}" \
    "$([ "${FLOW_MODE:-attended}" = unattended ] && echo approver || echo 사람)" \
    "$2" "$3" >>"$f" 2>/dev/null || true
}

# 사람 없이 고른 것은 아침에 한 곳에서 봐야 합니다.
# 답이 안 나오면 막습니다. 게이트가 조용히 열리면 없는 것만 못합니다.
#
# 무엇을 저울질할지는 `approver` 의 AGENT.md 가 갖습니다. 여기에 판단 기준을 적으면
# 프롬프트가 두 곳으로 갈립니다.
_decide() {
  local q=$1 opts=$2 ans f="$FLOW_WORK/approver/answer.txt"
  # **지난 답을 먼저 걷습니다.** 같은 워크플로를 다시 돌리면 앞 실행의 답이 남아
  # 있고, 그것이 이번 물음의 답으로 읽힙니다
  rm -f "$f" 2>/dev/null
  # 답을 산문에서 캐내지 않습니다. 다른 직군과 똑같이 **파일**로 받고
  # `checks.sh` 가 판정합니다. 그래야 틀렸을 때 재시도와 되먹임이 그대로 돕니다
  FLOW_GATE_OPTIONS="$opts" FLOW_GATE_QUESTION="$q" \
    "$FLOW_AGENTS/approver/run.sh" "${FLOW_ISSUE:-none}" >/dev/null 2>&1 || {
    # 답을 못 냈으면 막습니다. 여기서 통과시키면 게이트가 조용히 열립니다
    printf '막힘'
    printf '| %s | 막힘 | approver 가 답을 못 냈습니다 |\n' \
      "$q" >>"$FLOW_WORK/decisions.md" 2>/dev/null
    return 0
  }
  ans=$(head -n1 "$f" 2>/dev/null | sed 's/^ *//; s/ *$//')
  ans=${ans:-막힘}
  printf '%s' "$ans"
  printf '| %s | %s | approver 가 사람 없이 골랐습니다 |\n' \
    "$q" "$ans" >>"$FLOW_WORK/decisions.md" 2>/dev/null
}

# 사람이 직접 판정하는 자리입니다.
_gate_human() {
  local cur=$1 reason=$2
  flow_gate "${reason:-$cur 승인이 필요합니다}"
  FLOW_ANSWER=$(_gate_answer "$cur")
  # 뒷정리는 러너가 합니다. 어느 길로 답이 왔든 같은 상태가 됩니다
  _flow_drop gate "$cur"
  _flow_put meta status running
  flow_log "게이트 ${FLOW_ANSWER:-통과} · $cur"
  [ "$FLOW_ANSWER" = "막힘" ] && return 1
  return 0
}

# 스크립트가 판정하는 자리입니다. 물으면 답을 주고 다시 부릅니다.
# 한 번에 답이 나오는 갈림길만 있는 것이 아니라 되물어도 됩니다.
_gate_judge() {
  local cur=$1 judge=$2 rc
  while :; do
    flow_log "판정 · ${judge##*/} (${FLOW_MODE:-attended})"
    "$judge"
    rc=$?
    grep -q "^gate	$cur	" "$(_flow_file)" 2>/dev/null || return "$rc"
    FLOW_ANSWER=$(_gate_answer "$cur")
    _flow_drop gate "$cur"
    _flow_put meta status running
    flow_log "게이트 답 · $cur — ${FLOW_ANSWER:-통과}"
    # 예약어입니다. 판정자마다 따로 기억하게 두면 하나만 빠뜨려도 게이트가 열립니다
    [ "$FLOW_ANSWER" = "막힘" ] && return 1
  done
}

run_gate() {
  local cur=$1 file=$2 gate=$3 reason judge rc
  reason=$(flow_meta_of "$file" desc)
  GATE_NEXT=""
  export FLOW_ANSWER=""

  _flow_drop gate "$cur" 2>/dev/null
  rm -f "$FLOW_DIR/$FLOW_RUN.pass" 2>/dev/null
  _flow_put meta goto "" 2>/dev/null

  if [ "$gate" = human ]; then
    _gate_human "$cur" "$reason"
    rc=$?
  else
    judge="${FLOW_BASE_PIPE:-$PIPE}/$gate"
    [ -x "$judge" ] || { flow_log "✗ 판정자를 찾지 못했습니다: $gate"; return 1; }
    _gate_judge "$cur" "$judge"
    rc=$?
    [ "$rc" -eq 0 ] && flow_log "게이트 통과 · $cur (판정자)"
  fi

  if [ "$rc" -ne 0 ]; then
    flow_stage "$cur" fail 0 "게이트 거절"
    flow_log "✗ 게이트 거절 · $cur (exit $rc)"
    _flow_out $'\a'
    return 1
  fi

  # 판정자가 갈 곳을 정했으면 이 단계는 돌지 않습니다. "다시 짜와"가 그 경우입니다
  GATE_NEXT=$(awk -F'\t' '$1=="meta" && $2=="goto"{print $3; exit}' "$(_flow_file)" 2>/dev/null)
  [ -n "$GATE_NEXT" ] && _flow_put meta goto ""
  return 0
}
