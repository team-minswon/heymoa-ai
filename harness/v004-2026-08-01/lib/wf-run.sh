#!/usr/bin/env bash
# wf 러너 — 단계 스크립트를 순서대로 실행하고, 선언된 대로 분기한다.
#
#   wf-run.sh [파이프라인디렉터리] [--from 단계] [--name 이름]
#
# 파이프라인 디렉터리 기본값은 `.wf` 이고, 단계는 그 아래 `stages/` 다.
# 단계 파일은 실행 가능해야 한다(chmod +x). 번호 접두가 기본 순서다.
#
# 분기
#   # wf:on_ok   <단계>   성공하면 여기로. 없으면 다음 번호
#   # wf:on_fail <단계>   실패하면 여기로. 없으면 중단
#   wf_goto <단계>        스크립트 안에서 런타임 분기 (선언을 덮는다)
#
#   `end` 는 예약어다 — 파이프라인을 끝낸다. 실패 전용 갈래(90-*)가
#   번호순으로 딸려 들어오는 것을 막으려면 마지막 정상 단계에 `on_ok end` 를 준다.
#
# 게이트 — 켜고 끄는 플래그가 아니라 **누가 판정하나**다
#   # wf:gate human             사람이 판정한다. wf_gate_pass 로 통과
#   # wf:gate gates/spec.sh     그 스크립트가 판정한다
#
#   판정자는 넷 중 하나를 한다.
#     그냥 exit 0                     → 통과
#     exit != 0                       → 막힌다. on_fail 로 가거나 중단한다
#     wf_gate <물음> [선택지…]         → 답을 받아 판정자를 다시 부른다
#     wf_goto <단계>                  → 이 단계를 건너뛰고 그리로 간다 ("다시 짜와")
#
#   물으면 답이 `WF_ANSWER` 로 돌아온다. attended 면 사람이 대화창에서 답하고
#   (`scripts/wf-pass.sh`), unattended 면 main 이 골라서 `decisions.md` 에 남긴다.
#   판정자는 `WF_MODE` 를 보고 갈라 쓴다.
#
# 재시도
#   # wf:retry 2          실패 시 두 번 더

set -u
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$DIR/wf.sh"

PIPE=".wf"
FROM=""
NAME=""
MODE="attended"
while [ $# -gt 0 ]; do
  case "$1" in
    --from) FROM=$2; shift 2 ;;
    --name) NAME=$2; shift 2 ;;
    --mode) MODE=$2; shift 2 ;;
    -*) shift ;;
    *) PIPE=$1; shift ;;
  esac
done

case "$MODE" in
  attended | unattended) ;;
  *) echo "모드는 attended 나 unattended 입니다: $MODE" >&2; exit 1 ;;
esac
export WF_MODE="$MODE"

[ -d "$PIPE/stages" ] || {
  echo "단계 디렉터리가 없습니다: $PIPE/stages" >&2
  exit 1
}

export WF_STAGES="$PIPE/stages"
export WF_LIB="$DIR/wf.sh"   # 단계 스크립트가 source 해서 wf_log 등을 쓴다
export WF_RUN="${NAME:-$(basename "$(cd "$PIPE/.." && pwd)")}"

# hook은 pane 단위로 쓰고 러너는 이름 단위로 써서 상태 자리가 갈린다.
# 세션 상태에 "지금 이 워크플로가 돈다"를 한 줄 남겨 보드가 따라오게 한다.
# 세션 밖(cron·CI)이면 가리킬 자리가 없으므로 조용히 지나간다.
_session_state() {
  local pane=${TMUX_PANE:-${WEZTERM_PANE:-}}
  pane=${pane#%}
  [ -n "$pane" ] || return 1
  printf '%s/%s/%s.state' \
    "${HARNESS_RUNS:-${CLAUDE_PROJECT_DIR:-$PWD}/.harness/runs}" "$pane" "$pane"
}

# 끝난 워크플로를 보드가 계속 가리키지 않게 거둔다
_unlink_session() {
  local f tmp
  f=$(_session_state) || return 0
  [ -f "$f" ] || return 0
  tmp="$f.$$"
  grep -v '^meta	wf	' "$f" >"$tmp" 2>/dev/null &&
    mv -f "$tmp" "$f" 2>/dev/null || rm -f "$tmp" 2>/dev/null
}

_link_session() {
  local f tmp
  f=$(_session_state) || return 0
  [ -f "$f" ] || return 0
  tmp="$f.$$"
  { grep -v '^meta	wf	' "$f"; printf 'meta\twf\t%s\t%s\n' "$WF_RUN" "$WF_DIR"; } >"$tmp" 2>/dev/null &&
    mv -f "$tmp" "$f" 2>/dev/null || rm -f "$tmp" 2>/dev/null
}

# 게이트에 걸린 물음의 답을 받는다.
# 사람이 있으면 기다리고, 없으면 main 이 고른다. 무인에서 그냥 통과시키면
# 게이트가 있으나 마나가 되고, 그냥 막으면 밤새 아무것도 안 굴러간다.
_gate_answer() {
  local f q opts
  f=$(_wf_file)
  q=$(awk -F'\t' -v k="$1" '$1=="gate" && $2==k{print $3; exit}' "$f" 2>/dev/null)
  opts=$(awk -F'\t' -v k="$1" '$1=="gate" && $2==k{print $4; exit}' "$f" 2>/dev/null)
  [ "$WF_MODE" = unattended ] && _decide "$q" "$opts" >"$WF_DIR/$WF_RUN.pass"
  # 신호를 만드는 방법은 여럿이고 전부 이 파일로 모인다: wf-pass.sh · wf_gate_pass
  while [ ! -e "$WF_DIR/$WF_RUN.pass" ]; do sleep 0.5; done
  cat "$WF_DIR/$WF_RUN.pass"
  rm -f "$WF_DIR/$WF_RUN.pass" 2>/dev/null
}

# 사람이 대신 고른 것은 아침에 한 곳에서 봐야 한다.
# 답이 안 나오면 막는다 — 게이트가 조용히 열리면 없는 것만 못하다
_decide() {
  local q=$1 opts=$2 ans
  ans=$(claude -p "게이트 물음에 답하세요. 고른 것만 한 줄로 씁니다. 설명하지 마세요.
고를 근거가 없으면 '막힘'이라고 답하세요.

물음: $q${opts:+
선택지: ${opts//|/, }}" 2>/dev/null | head -n1)
  ans=${ans:-막힘}
  printf '%s' "$ans"
  printf '| %s | %s | 사람 없이 골랐습니다 |\n' "$q" "$ans" >>"$WF_WORK/decisions.md" 2>/dev/null
}

# 이름 → 파일 경로
path_of() {
  local want=$1 f
  while IFS= read -r f; do
    [ "$(wf_stage_name "$f")" = "$want" ] && { printf '%s' "$f"; return 0; }
  done < <(wf_stage_files "$WF_STAGES")
  return 1
}

# 번호순 다음 단계
next_of() {
  local cur=$1 f seen=0
  while IFS= read -r f; do
    if [ "$seen" = 1 ]; then
      wf_stage_name "$f"
      return 0
    fi
    [ "$(wf_stage_name "$f")" = "$cur" ] && seen=1
  done < <(wf_stage_files "$WF_STAGES")
  return 1
}

first_stage() { wf_stage_files "$WF_STAGES" | head -n1 | while IFS= read -r f; do wf_stage_name "$f"; done; }

# 단계들이 산출물을 주고받는 자리. 러너가 만들고 지우지 않는다 —
# 실패했을 때 남아 있어야 무엇이 나왔는지 볼 수 있다.
export WF_WORK="${WF_WORK:-$WF_DIR/$WF_RUN.work}"
mkdir -p "$WF_WORK"

wf_clear
wf_init "$WF_RUN" --label "${WF_LABEL:-$WF_RUN}" --stages-dir "$WF_STAGES"
_link_session

CUR="${FROM:-$(first_stage)}"
[ -n "$CUR" ] || {
  echo "실행할 단계가 없습니다. 파일이 실행 가능한지(chmod +x) 확인하세요." >&2
  wf_done fail
  exit 1
}

FAILED=0

while [ -n "$CUR" ]; do
  FILE=$(path_of "$CUR") || {
    wf_log "✗ 단계를 찾지 못했습니다: $CUR"
    FAILED=1
    break
  }

  export WF_STAGE="$CUR"

  # --- 게이트: 실행 전에 누가 판정한다 ---------------------------------------
  GATE=$(wf_meta_word "$FILE" gate)
  if [ -n "$GATE" ]; then
    REASON=$(wf_meta_of "$FILE" desc)
    _wf_drop gate "$CUR" 2>/dev/null
    rm -f "$WF_DIR/$WF_RUN.pass" 2>/dev/null
    _wf_put meta goto "" 2>/dev/null

    export WF_ANSWER=""
    grc=0

    if [ "$GATE" = "human" ]; then
      wf_gate "${REASON:-$CUR 승인이 필요합니다}"
      WF_ANSWER=$(_gate_answer "$CUR")
      # 뒷정리는 러너가 한다 — 신호만 받으면 어느 경로로 왔든 같은 상태가 된다
      _wf_drop gate "$CUR"
      _wf_put meta status running
      [ "$WF_ANSWER" = "막힘" ] && grc=1
      wf_log "게이트 ${WF_ANSWER:-통과} · $CUR"
    else
      JUDGE="$PIPE/$GATE"
      [ -x "$JUDGE" ] || { wf_log "✗ 판정자를 찾지 못했습니다: $GATE"; FAILED=1; break; }
      # 판정자가 물으면 답을 주고 다시 부른다. 되물어도 된다 —
      # 한 번에 답이 나오는 갈림길만 있는 게 아니다
      while :; do
        wf_log "판정 · $GATE ($WF_MODE)"
        "$JUDGE"
        grc=$?
        grep -q "^gate	$CUR	" "$(_wf_file)" 2>/dev/null || break
        WF_ANSWER=$(_gate_answer "$CUR")
        _wf_drop gate "$CUR"
        _wf_put meta status running
        wf_log "게이트 답 · $CUR — ${WF_ANSWER:-통과}"
        # 예약어. 판정자마다 따로 기억하게 두면 하나만 빠뜨려도 게이트가 열린다
        [ "$WF_ANSWER" = "막힘" ] && { grc=1; break; }
      done
    fi

    if [ "$grc" -ne 0 ]; then
      # 판정자가 막았다. 통과가 아니다 — 대체 판정이 비어 있어도 여기로 온다
      wf_stage "$CUR" fail 0 "게이트 거절"
      wf_log "✗ 게이트 거절 · $CUR (exit $grc)"
      _wf_out $'\a'
      FAILED=1
      NEXT=$(wf_meta_word "$FILE" on_fail)
      [ -n "$NEXT" ] || break
      [ "$NEXT" = "end" ] && break
      CUR="$NEXT"
      continue
    fi
    [ "$GATE" = "human" ] || wf_log "게이트 통과 · $CUR (판정자)"

    # 판정자가 갈 곳을 정했으면 이 단계는 돌지 않는다. "다시 짜와"가 그 경우다
    GOTO=$(awk -F'\t' '$1=="meta" && $2=="goto"{print $3; exit}' "$(_wf_file)" 2>/dev/null)
    if [ -n "$GOTO" ]; then
      _wf_put meta goto ""
      wf_stage "$CUR" skip 0
      [ "$GOTO" = "end" ] && break
      CUR="$GOTO"
      continue
    fi
  fi

  # --- 실행 ----------------------------------------------------------------
  RETRY=$(wf_meta_word "$FILE" retry); RETRY=${RETRY:-0}
  DESC=$(wf_meta_of "$FILE" desc)
  attempt=0
  rc=1
  t0=$(date +%s)

  while :; do
    attempt=$((attempt + 1))
    if [ "$attempt" -gt 1 ]; then
      wf_stage "$CUR" running 0 "${attempt}회차"
      wf_log "재시도 ${attempt}/$((RETRY + 1))"
    else
      wf_stage "$CUR" running 0 "$DESC"
    fi
    _wf_put meta goto "" 2>/dev/null
    [ "$attempt" -eq 1 ] && _wf_drop note "$CUR" 2>/dev/null

    # 경과 시간을 계속 갱신하는 백그라운드 하나. 없으면 화면이 멈춰 보인다.
    (
      s=0
      while :; do
        sleep 1
        s=$((s + 1))
        wf_stage "$CUR" running "$s" "$DESC" 2>/dev/null || exit 0
      done
    ) &
    TICKER=$!

    "$FILE"
    rc=$?

    kill "$TICKER" 2>/dev/null
    wait "$TICKER" 2>/dev/null

    [ "$rc" -eq 0 ] && break
    [ "$attempt" -gt "$RETRY" ] && break
  done

  t1=$(date +%s)
  DUR=$((t1 - t0))

  # --- 다음 단계 결정 -------------------------------------------------------
  GOTO=$(awk -F'\t' '$1=="meta" && $2=="goto"{print $3; exit}' "$(_wf_file)" 2>/dev/null)

  if [ "$rc" -eq 0 ]; then
    wf_stage "$CUR" ok "$DUR" "$DESC"
    wf_log "✓ $CUR (${DUR}s)"
    NEXT="${GOTO:-$(wf_meta_word "$FILE" on_ok)}"
    [ -n "$NEXT" ] || NEXT=$(next_of "$CUR" || true)
  else
    wf_stage "$CUR" fail "$DUR" "exit $rc"
    wf_log "✗ $CUR (${DUR}s, exit $rc)"
    _wf_out $'\a'
    # 실패 경로를 한 번이라도 타면 전체는 실패다. 리포트를 잘 썼다고
    # 빌드가 성공한 것이 아니다.
    FAILED=1
    NEXT="${GOTO:-$(wf_meta_word "$FILE" on_fail)}"
    [ -n "$NEXT" ] || break # on_fail 이 없으면 중단한다
  fi

  [ "$NEXT" = "end" ] && break
  CUR="$NEXT"
done

# 안 지나간 단계는 skip 으로 남긴다 — 어느 갈래로 갔는지가 보인다
while IFS= read -r f; do
  n=$(wf_stage_name "$f")
  st=$(awk -F'\t' -v k="$n" '$1=="stage" && $2==k{print $3; exit}' "$(_wf_file)" 2>/dev/null)
  [ "$st" = "pending" ] && wf_stage "$n" skip 0
done < <(wf_stage_files "$WF_STAGES")

unset WF_STAGE
_unlink_session
if [ "$FAILED" -eq 0 ]; then
  wf_done ok
  exit 0
else
  wf_done fail
  exit 1
fi
