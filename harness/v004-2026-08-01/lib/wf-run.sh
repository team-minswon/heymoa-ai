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
#   판정자는 셋 중 하나를 한다.
#     wf_gate 를 부르고 exit 0   → 사람에게 넘긴다. 러너가 통과 신호를 기다린다
#     그냥 exit 0                → 통과
#     exit != 0                  → 막힌다. on_fail 로 가거나 중단한다
#
#   무인(`--mode unattended`)에서 사람을 빼려면 판정자 안에 대체 판정을 적어야
#   한다. 안 적으면 통과가 아니라 막힘이다 — 게이트를 끄는 것이 공짜면 항상
#   꺼진다. 판정자는 `WF_MODE` 를 보고 갈라 쓴다.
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

    if [ "$GATE" = "human" ]; then
      wf_gate "${REASON:-$CUR 승인이 필요합니다}"
      grc=0
    else
      JUDGE="$PIPE/$GATE"
      [ -x "$JUDGE" ] || { wf_log "✗ 판정자를 찾지 못했습니다: $GATE"; FAILED=1; break; }
      wf_log "판정 · $GATE ($WF_MODE)"
      "$JUDGE"
      grc=$?
    fi

    if grep -q "^gate	$CUR	" "$(_wf_file)" 2>/dev/null; then
      # 판정자가 사람에게 넘겼다. 신호를 만드는 방법은 셋이고 전부 이 파일로 모인다:
      #   LEADER+y (플러그인) · wf-pass.sh · wf_gate_pass
      while [ ! -e "$WF_DIR/$WF_RUN.pass" ]; do sleep 0.5; done
      rm -f "$WF_DIR/$WF_RUN.pass" 2>/dev/null
      # 뒷정리는 러너가 한다 — 신호만 받으면 어느 경로로 왔든 같은 상태가 된다
      _wf_drop gate "$CUR"
      _wf_put meta status running
      wf_log "게이트 통과 · $CUR (사람)"
    elif [ "$grc" -ne 0 ]; then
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
    else
      wf_log "게이트 통과 · $CUR (판정자)"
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
if [ "$FAILED" -eq 0 ]; then
  wf_done ok
  exit 0
else
  wf_done fail
  exit 1
fi
