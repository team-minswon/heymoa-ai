#!/usr/bin/env bash
# 워크플로 러너 — 단계 스크립트를 순서대로 실행하고, 선언된 대로 분기한다.
#
#   run.sh <워크플로 디렉터리> [--from 단계] [--name 이름]
#
# 단계는 그 아래 `stages/` 다. `extends` 가 있으면 그것이 가리키는 워크플로 것을 쓴다.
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
#   (`bin/flow-answer`), unattended 면 main 이 골라서 `decisions.md` 에 남긴다.
#   판정자는 `WF_MODE` 를 보고 갈라 쓴다.
#
# 재시도
#   # wf:retry 2          실패 시 두 번 더

set -u
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$DIR/wf.sh"
source "$DIR/judge.sh"
source "$DIR/screen.sh"

PIPE=".wf"
FROM=""
NAME=""
# 모드는 **워크플로가 정합니다**. 폴더에 `unattended` 가 있으면 무인입니다.
# 진입점이 플래그로 갈랐을 때는 같은 워크플로가 두 가지로 돌아서, 어느 쪽이었는지를
# 나중에 로그로 되짚어야 했습니다
MODE="${WF_MODE:-attended}"
while [ $# -gt 0 ]; do
  case "$1" in
    --from) FROM=$2; shift 2 ;;
    --name) NAME=$2; shift 2 ;;
    -*) shift ;;
    *) PIPE=$1; shift ;;
  esac
done

# 사람이 없는 워크플로는 폴더에 `unattended` 로 밝힙니다. 같은 워크플로를 모드
# 플래그로 두 가지로 돌리면, 어느 쪽으로 돌았는지 나중에 로그를 봐야 압니다
[ -f "$PIPE/unattended" ] && MODE=unattended
case "$MODE" in
  attended | unattended) ;;
  *) echo "모드는 attended 나 unattended 입니다: $MODE" >&2; exit 1 ;;
esac
export WF_MODE="$MODE"

# 단계와 게이트를 다른 워크플로 것으로 쓰는 워크플로는 `extends` 한 줄로 밝힙니다.
# 두 벌을 두면 한쪽만 고쳐지고, 갈라진 것은 돌려봐야만 보입니다
export WF_BASE_PIPE="$PIPE"
if [ -f "$PIPE/extends" ]; then
  WF_BASE_PIPE=$(cd "$PIPE/../$(head -n1 "$PIPE/extends")" 2>/dev/null && pwd) || {
    echo "extends 가 가리키는 워크플로가 없습니다: $(head -n1 "$PIPE/extends")" >&2
    exit 1
  }
fi

[ -d "$WF_BASE_PIPE/stages" ] || {
  echo "단계 디렉터리가 없습니다: $WF_BASE_PIPE/stages" >&2
  exit 1
}

export WF_STAGES="$WF_BASE_PIPE/stages"
export WF_LIB="$DIR/wf.sh"        # 단계 스크립트가 source 해서 wf_log 등을 쓴다
export WF_AGENTS="$DIR/../agents"  # 단계가 직군을 부르는 자리
export WF_BIN="$DIR/../bin"        # 단계가 다른 워크플로를 부르는 자리
export WF_RUN="${NAME:-$(basename "$(cd "$PIPE/.." && pwd)")}"

# 이슈가 있어야 도는 파이프라인은 `needs-issue` 파일로 선언한다.
# 스크립트를 grep 하면 `${WF_ISSUE:-none}` 처럼 없어도 되는 자리까지 걸린다
if [ -f "$PIPE/needs-issue" ] && [ -z "${WF_ISSUE:-}" ]; then
  echo "이 워크플로는 이슈가 필요합니다: flow $WF_RUN APP-<번호>" >&2
  exit 1
fi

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

# 링크는 스택이다. 워크플로가 워크플로를 부르면 안쪽 것을 보여줘야 한다.
# 보드는 첫 줄만 읽으므로 새로 시작한 것이 맨 앞에 온다.
_unlink_session() {
  local f tmp
  f=$(_session_state) || return 0
  [ -f "$f" ] || return 0
  tmp="$f.$$"
  grep -v "^meta	wf	$WF_RUN	" "$f" >"$tmp" 2>/dev/null &&
    mv -f "$tmp" "$f" 2>/dev/null || rm -f "$tmp" 2>/dev/null
}

_link_session() {
  local f tmp
  f=$(_session_state) || return 0
  [ -f "$f" ] || return 0
  tmp="$f.$$"
  { printf 'meta\twf\t%s\t%s\n' "$WF_RUN" "$WF_DIR"
    grep -v "^meta	wf	$WF_RUN	" "$f"; } >"$tmp" 2>/dev/null &&
    mv -f "$tmp" "$f" 2>/dev/null || rm -f "$tmp" 2>/dev/null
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
wf_init "$WF_RUN" --label "${WF_LABEL:-$WF_RUN}" --stages-dir "$WF_STAGES" || {
  echo "상태를 못 씁니다. 이대로 돌면 화면도 판정도 아무것도 못 봅니다." >&2
  exit 1
}
_link_session
# 바깥 워크플로가 없으면 이 실행이 화면 주인이다. 자식은 화면에 손대지 않는다
WF_SCREEN_OWNER=0
[ -z "${WF_PARENT:-}" ] && WF_SCREEN_OWNER=1
screen_open "$PIPE"
export WF_PARENT="${WF_PARENT:-$WF_RUN}"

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
    if run_gate "$CUR" "$FILE" "$GATE"; then
      if [ -n "$GATE_NEXT" ]; then
        wf_stage "$CUR" skip 0
        [ "$GATE_NEXT" = "end" ] && break
        CUR="$GATE_NEXT"
        continue
      fi
    else
      FAILED=1
      NEXT=$(wf_meta_word "$FILE" on_fail)
      [ -n "$NEXT" ] || break
      [ "$NEXT" = "end" ] && break
      CUR="$NEXT"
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
# 협업형은 화면을 남깁니다. 사람이 이어서 봐야 하는 것이 거기 떠 있습니다
# 협업형은 사람이 이어서 봐야 하는 것이 떠 있으므로 그대로 둡니다
[ "$(sed -n 2p "$PIPE/about" 2>/dev/null)" = "협업" ] || screen_close "$PIPE"

# 협업형은 마지막에 main 에게 무엇을 이어받으라고 알려 줍니다.
# 스크립트가 대화를 몰아갈 수는 없으므로 상만 차리고 넘깁니다
if [ -f "$PIPE/brief.md" ] && [ "$FAILED" -eq 0 ]; then
  printf '\n'; cat "$PIPE/brief.md"
fi
if [ "$FAILED" -eq 0 ]; then
  wf_done ok
  exit 0
else
  wf_done fail
  exit 1
fi
