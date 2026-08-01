#!/usr/bin/env bash
# wf 상태판. pane 하나가 한 섹션을 그린다.
#
#   wf-board.sh stages     단계 진행 (분기·게이트 포함)
#   wf-board.sh menu       돌릴 수 있는 워크플로 목록 (놀고 있을 때 stages 가 이걸로 바뀐다)
#   wf-board.sh actors     지금 붙어 있는 것들
#   wf-board.sh log        진행 로그
#   wf-board.sh all        셋을 한 pane 에
#
# 상태 파일만 읽는다 — 누가 무엇을 돌리는지 모른다.
#   $WF_DIR/$WF_RUN.state   지금 어떤가
#   $WF_DIR/$WF_RUN.log     무슨 일이 있었나

set -u
MODE="${1:-all}"
WF_DIR="${WF_DIR:-${TMPDIR:-/tmp}/wf}"
WF_RUN="${2:-${WF_RUN:-}}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

DIM=$'\033[38;5;246m'
GOLD=$'\033[38;5;180m'
SAGE=$'\033[38;5;108m'
ROSE=$'\033[38;5;174m'
LAV=$'\033[38;5;146m'
SILV=$'\033[38;5;253m'
STEEL=$'\033[38;5;110m'
B=$'\033[1m'
N=$'\033[0m'

HIDE=$'\033[?25l'
SHOW=$'\033[?25h'
HOME_=$'\033[H'
CLEAR=$'\033[2J'
EL=$'\033[K'

cleanup() { printf '%s' "$SHOW"; }
trap cleanup EXIT
printf '%s%s' "$HIDE" "$CLEAR"
printf '\033]0;wf:%s\007' "$MODE"

SPIN=('⠋' '⠙' '⠹' '⠸' '⠼' '⠴' '⠦' '⠧' '⠇' '⠏')
frame=0

resize() { ROWS=$(tput lines 2>/dev/null || echo 24); }
resize
trap resize WINCH

# 세션이 워크플로를 돌리고 있으면 그쪽으로 따라간다.
# hook은 pane 단위로, 러너는 이름 단위로 상태를 써서 자리가 갈리는데,
# 러너가 세션 상태에 `meta wf <이름> <디렉터리>` 한 줄을 남겨 둔다.
# stages 는 그 줄을 따라가고 나머지 섹션은 세션 자리를 그대로 본다.
follow_wf() {
  local f=$WF_DIR/$1.state line
  [ -f "$f" ] || return 1
  line=$(awk -F'\t' '$1=="meta" && $2=="wf"{print $3"\t"$4; exit}' "$f" 2>/dev/null)
  [ -n "$line" ] || return 1
  printf '%s' "$line"
}

# 실행 이름을 안 주면 가장 최근에 갱신된 것을 따라간다.
# (한 상태 디렉터리에 파이프라인 여러 개가 동시에 돌 수 있다)
find_run() {
  [ -n "$WF_RUN" ] && { printf '%s' "$WF_RUN"; return; }
  local newest="" f b
  for f in "$WF_DIR"/*.state; do
    [ -e "$f" ] || continue
    if [ -z "$newest" ] || [ "$f" -nt "$newest" ]; then newest=$f; fi
  done
  [ -n "$newest" ] || return 0
  b=${newest##*/}
  printf '%s' "${b%.state}"
}

mark_of() {
  case "$1" in
    ok) printf '%s✓%s' "$SAGE" "$N" ;;
    fail) printf '%s✗%s' "$ROSE" "$N" ;;
    running) printf '%s%s%s' "$GOLD" "$sp" "$N" ;;
    gate) printf '%s⏸%s' "$LAV" "$N" ;;
    skip) printf '%s⊘%s' "$DIM" "$N" ;;
    *) printf '%s·%s' "$DIM" "$N" ;;
  esac
}

col_of() {
  case "$1" in
    ok) printf '%s' "$SILV" ;;
    fail) printf '%s%s' "$ROSE" "$B" ;;
    running) printf '%s%s' "$GOLD" "$B" ;;
    gate) printf '%s%s' "$LAV" "$B" ;;
    skip) printf '%s' "$DIM" ;;
    *) printf '%s' "$DIM" ;;
  esac
}

secs_fmt() {
  local s=${1%%.*}
  [ -z "$s" ] && s=0
  if [ "$s" -ge 60 ]; then printf '%dm%02ds' $((s / 60)) $((s % 60));
  else printf '%ss' "$s"; fi
}

field() { awk -F'\t' -v k="$2" -v n="$3" '$1==k && $2==n {print $3; exit}' "$1" 2>/dev/null; }

# 토큰은 자리를 많이 먹어서 줄여 씁니다. 정확한 수는 metrics 가 갖습니다
num_fmt() {
  local n=${1:-0}
  case "$n" in '' | *[!0-9]*) printf '0'; return ;; esac
  if [ "$n" -ge 1000000 ]; then printf '%d.%dM' $((n / 1000000)) $(((n % 1000000) / 100000))
  elif [ "$n" -ge 1000 ]; then printf '%dk' $((n / 1000))
  else printf '%d' "$n"; fi
}

# --- 섹션 ------------------------------------------------------------------

# 놀고 있을 때 무엇을 돌릴 수 있는지. 빈 진행률을 보여주는 것보다 쓸모 있다.
sec_menu() {
  local out="" d name n about last n_all=0
  out+="  ${LAV}${B}WORKFLOWS${N}${EL}"$'\n'
  out+="  ${DIM}────────────────────${N}${EL}"$'\n'
  for d in "$ROOT"/harness/v*/workflows/*/; do
    [ -d "$d/stages" ] || continue
    name=${d%/}; name=${name##*/}
    n=$(find "$d/stages" -maxdepth 1 -type f -perm -u+x 2>/dev/null | wc -l | tr -d ' ')
    about=$(head -n1 "${d}about" 2>/dev/null)
    out+="  ${SILV}${B}${name}${N} ${DIM}${n}단계${N}"
    # 지난 실행이 어떻게 끝났나. 어제 깨진 것이 목록에 보여야 다시 안 밟는다
    last=$(field "$ROOT/.harness/runs/$name/$name.state" meta status)
    case "$last" in
      ok) out+=" ${SAGE}✓${N}" ;;
      fail) out+=" ${ROSE}✗${N}" ;;
      gate) out+=" ${LAV}⏸${N}" ;;
      running) out+=" ${GOLD}${sp}${N}" ;;
    esac
    out+="${EL}"$'\n'
    [ -n "$about" ] && out+="    ${DIM}${about}${N}${EL}"$'\n'
    n_all=$((n_all + 1))
  done
  ((n_all == 0)) && out+="  ${DIM}아직 없음${N}${EL}"$'\n'
  out+="${EL}"$'\n'
  out+="  ${DIM}scripts/wf.sh <이름>${N}${EL}"$'\n'
  printf '%s' "$out"
}

sec_stages() {
  local f=$1 out="" kind name st dur note n_ok=0 n_all=0 label status memo
  label=$(field "$f" meta label)
  status=$(field "$f" meta status)

  # 도는 것이 없으면 목록을 대신 그린다
  grep -q '^stage	' "$f" 2>/dev/null || { sec_menu; return; }

  out+="  ${LAV}${B}PIPELINE${N}"
  [ -n "$label" ] && out+=" ${DIM}${label}${N}"
  out+="${EL}"$'\n'
  out+="  ${DIM}────────────────────${N}${EL}"$'\n'

  [ -f "$f" ] || { printf '%s  %s대기 중…%s%s\n' "$out" "$DIM" "$N" "$EL"; return; }

  while IFS=$'\t' read -r kind name st dur note; do
    [ "$kind" = "stage" ] || continue
    n_all=$((n_all + 1))
    [ "$st" = "ok" ] && n_ok=$((n_ok + 1))
    out+="  $(mark_of "$st") $(col_of "$st")${name}${N}"
    if [ -n "${dur:-}" ] && [ "$dur" != "0" ]; then
      out+=" ${DIM}$(secs_fmt "$dur")${N}"
    fi
    if [ -n "${note:-}" ] && [ "$st" != "skip" ]; then
      out+=" ${DIM}${note}${N}"
    fi
    # 스크립트가 남긴 메모 (회차 등)
    memo=$(awk -F'\t' -v k="$name" '$1=="note" && $2==k{print $3; exit}' "$f" 2>/dev/null)
    [ -n "$memo" ] && out+=" ${STEEL}${memo}${N}"
    [ "$st" = "skip" ] && out+=" ${DIM}안 지남${N}"
    out+="${EL}"$'\n'
  done <"$f"

  # 게이트 물음. 단계 줄에 이미 ⏸ 가 있으니 여기서는 물음만 덧붙인다
  local gname gq gopts
  while IFS=$'\t' read -r kind gname gq gopts; do
    [ "$kind" = "gate" ] || continue
    out+="    ${LAV}${B}${gq}${N}${EL}"$'\n'
    [ -n "${gopts:-}" ] && out+="    ${STEEL}${gopts//|/   }${N}${EL}"$'\n'
    out+="    ${DIM}대화창에서 답하세요${N}${EL}"$'\n'
  done <"$f"

  out+="${EL}"$'\n'
  case "$status" in
    ok) out+="  ${SAGE}${n_ok}/${n_all} 완료${N}${EL}"$'\n' ;;
    fail) out+="  ${ROSE}실패로 멈췄습니다${N}${EL}"$'\n' ;;
    gate) out+="  ${LAV}승인 대기${N}${EL}"$'\n' ;;
    *) out+="  ${DIM}${n_ok}/${n_all}${N}${EL}"$'\n' ;;
  esac
  printf '%s' "$out"
}

sec_actors() {
  local f=$1 out="" kind name st dur use n=0
  out+="  ${LAV}${B}AGENTS${N}${EL}"$'\n'
  out+="  ${DIM}────────────────────${N}${EL}"$'\n'
  if [ -f "$f" ]; then
    while IFS=$'\t' read -r kind name st dur use; do
      [ "$kind" = "actor" ] || continue
      n=$((n + 1))
      out+="  $(mark_of "$st") $(col_of "$st")${name}${N}"
      if [ -n "${dur:-}" ] && [ "$dur" != "0" ]; then
        out+=" ${DIM}$(secs_fmt "$dur")${N}"
      fi
      if [ -n "${use:-}" ]; then
        out+=" ${STEEL}↑$(num_fmt "${use%%/*}") ↓$(num_fmt "${use##*/}")${N}"
      fi
      out+="${EL}"$'\n'
    done <"$f"
  fi
  ((n == 0)) && out+="  ${DIM}없음${N}${EL}"$'\n'
  printf '%s' "$out"
}

sec_links() {
  local f=$1 out="" kind label url n=0
  [ -f "$f" ] || return 0
  while IFS=$'\t' read -r kind label url; do
    [ "$kind" = "link" ] || continue
    n=$((n + 1))
    out+="  ${STEEL}${label}${N}${EL}"$'\n'
  done <"$f"
  ((n > 0)) && printf '%s\n%s' "$EL" "$out"
}

# 진행 로그. tail -f 를 안 쓰는 이유: 실행이 바뀌면 따라가야 하고 마크에 색을 입힌다.
sec_log() {
  local run=$1 out="" body="" n=0 ts stage msg mark
  local file="$WF_DIR/$run.log"
  local room=$((ROWS - 4))
  ((room < 3)) && room=3

  out+="  ${LAV}${B}LOG${N}${EL}"$'\n'
  out+="  ${DIM}────────────────────${N}${EL}"$'\n'
  [ -f "$file" ] || { printf '%s  %s아직 없음%s%s\n' "$out" "$DIM" "$N" "$EL"; return; }

  while IFS=$'\t' read -r ts stage msg; do
    case "$msg" in
      ✓*) mark="$SAGE" ;;
      ✗*) mark="$ROSE" ;;
      ⏸* | →*) mark="$LAV" ;;
      *) mark="$SILV" ;;
    esac
    body+="  ${DIM}${ts}${N} ${STEEL}${stage}${N} ${mark}${msg}${N}${EL}"$'\n'
    n=$((n + 1))
  done < <(tail -n "$room" "$file" 2>/dev/null)

  ((n == 0)) && body="  ${DIM}아직 없음${N}${EL}"$'\n'
  printf '%s%s' "$out" "$body"
}

# --- 루프 ------------------------------------------------------------------

while :; do
  frame=$(((frame + 1) % 10))
  sp="${SPIN[$frame]}"
  run=$(find_run)
  f="$WF_DIR/$run.state"

  # 워크플로가 도는 중이면 단계는 그쪽 파일에서 읽는다
  sf=$f
  if link=$(follow_wf "$run"); then
    sf="${link#*$'\t'}/${link%%$'\t'*}.state"
    [ -f "$sf" ] || sf=$f
  fi

  out="${EL}"$'\n'
  if [ -z "$run" ]; then
    out+="  ${DIM}대기 중…${N}${EL}"$'\n'
  else
    case "$MODE" in
      menu) out+=$(sec_menu) ;;
      stages) out+=$(sec_stages "$sf") ;;
      actors | agents) out+=$(sec_actors "$f") ;;
      log) out+=$(sec_log "$run") ;;
      all)
        out+=$(sec_stages "$sf")
        out+="${EL}"$'\n'
        out+=$(sec_actors "$f")
        out+=$(sec_links "$f")
        ;;
      *) out+="  usage: wf-board.sh [stages|menu|actors|log|all] [실행이름]" ;;
    esac
  fi

  printf '%s%s\n\033[J' "$HOME_" "$out"
  sleep 0.12
done
