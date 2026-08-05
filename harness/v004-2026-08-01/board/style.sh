#!/usr/bin/env bash
# 화면에 쓰는 색과 기호, 숫자 포맷입니다. 무엇을 그리는지는 `sections.sh` 가 정하고
# 여기는 어떻게 보이는지만 정합니다.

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
printf '\033]0;flow:%s\007' "$MODE"

SPIN=('⠋' '⠙' '⠹' '⠸' '⠼' '⠴' '⠦' '⠧' '⠇' '⠏')
frame=0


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

