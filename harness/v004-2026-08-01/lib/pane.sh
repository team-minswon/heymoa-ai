#!/usr/bin/env bash
# 이름 붙은 pane 하나를 열고 닫습니다. 화면 구성을 작업에 맞춰 바꾸는 손잡이입니다.
#
#   pane.sh open <이름> [--right|--left|--top|--bottom] [--of <이름>] [--percent N] -- <명령…>
#   pane.sh close <이름>
#   pane.sh close-all
#   pane.sh sweep           등록부에 없는 떠돌이만 줍는다
#   pane.sh list
#
# 같은 이름으로 다시 열면 먼저 닫습니다 — 두 번 불러도 하나만 남습니다.
# `--of`를 생략하면 지금 이 pane 을 가릅니다.
#
# 등록부는 `$FLOW_DIR/panes.tsv` 이고 `이름 · 종류 · id` 세 칸입니다.
# 터미널이 죽으면 등록부만 남는데, 닫기가 실패해도 조용히 지나갑니다.

set -uo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"   # 레포. 새 pane 의 작업 폴더

self="${TMUX_PANE:-${WEZTERM_PANE:-}}"
self="${self#%}"
[ -n "$self" ] || { echo "터미널 pane 밖입니다." >&2; exit 1; }

# 등록부는 **세션** 것입니다. `FLOW_DIR` 을 쓰면 러너가 그것을 워크플로 자리로 바꿔서
# 세션 등록부와 갈립니다. 그러면 갱신이 안 되고 pane 이 늘기만 합니다.
# pane 은 터미널에 붙어 있지 실행에 붙어 있지 않습니다
runs="${HARNESS_RUNS:-$root/.harness/runs}"
reg="$runs/$self/panes.tsv"
mkdir -p "$runs/$self" 2>/dev/null

_id_of() { [ -f "$reg" ] && awk -F'\t' -v k="$1" '$1==k{print $3; exit}' "$reg"; }
_kind_of() { [ -f "$reg" ] && awk -F'\t' -v k="$1" '$1==k{print $2; exit}' "$reg"; }
_forget() {
  [ -f "$reg" ] || return 0
  grep -v "^$1	" "$reg" >"$reg.$$" 2>/dev/null && mv -f "$reg.$$" "$reg" || rm -f "$reg.$$"
}

# 등록부에 죽은 pane 이 남으면 배치가 어긋납니다. 실제로 살아 있는 것만 남깁니다.
# 사람이 손으로 닫거나 워크플로가 죽으면 등록부만 남습니다
_prune_dead() {
  [ -f "$reg" ] || return 0
  local alive n k i tmp
  if command -v wezterm >/dev/null 2>&1; then
    alive=" $(wezterm cli list --format json 2>/dev/null |
      sed -n 's/.*"pane_id": *\([0-9]*\).*/\1/p' | tr '\n' ' ')"
  fi
  [ -n "${TMUX:-}" ] && alive="$alive $(tmux list-panes -a -F '#{pane_id}' 2>/dev/null | tr '\n' ' ')"
  [ -n "${alive// /}" ] || return 0
  tmp="$reg.$$"
  while IFS=$'\t' read -r n k i; do
    case " $alive " in *" $i "*) printf '%s\t%s\t%s\n' "$n" "$k" "$i" ;; esac
  done <"$reg" >"$tmp" 2>/dev/null
  mv -f "$tmp" "$reg" 2>/dev/null || rm -f "$tmp" 2>/dev/null
}

_close() {
  local id kind
  id=$(_id_of "$1"); kind=$(_kind_of "$1")
  [ -n "$id" ] || return 0
  case "$kind" in
    wez) wezterm cli kill-pane --pane-id "$id" 2>/dev/null ;;
    tmux) tmux kill-pane -t "$id" 2>/dev/null ;;
  esac
  _forget "$1"
}

# 등록부가 사라지면 pane이 샙니다. 보드 pane은 제목이 `flow:`로 시작하니 그걸로 줍습니다.
# 살아 있는 세션 것까지 죽이지 않게, 모든 등록부를 합쳐서 빼고 남은 것만 봅니다
_sweep() {
  local live id title
  live=$(cat "$runs"/*/panes.tsv 2>/dev/null | cut -f3 | tr '\n' ' ')
  if command -v wezterm >/dev/null 2>&1; then
    while IFS=$'\t' read -r id title; do
      case "$title" in flow:*) ;; *) continue ;; esac
      case " $live " in *" $id "*) continue ;; esac
      wezterm cli kill-pane --pane-id "$id" 2>/dev/null && echo "떠돌던 것 정리: $id ($title)"
    done < <(wezterm cli list --format json 2>/dev/null |
      python3 -c 'import json,sys
for p in json.load(sys.stdin): print(p["pane_id"], p["title"], sep="\t")' 2>/dev/null)
  fi
  [ -n "${TMUX:-}" ] || return 0
  while IFS=' ' read -r id title; do
    case "$title" in flow:*) ;; *) continue ;; esac
    case " $live " in *" $id "*) continue ;; esac
    tmux kill-pane -t "$id" 2>/dev/null && echo "떠돌던 것 정리: $id ($title)"
  done < <(tmux list-panes -a -F '#{pane_id} #{pane_title}' 2>/dev/null)
}

cmd="${1:-list}"; shift 2>/dev/null
_prune_dead

case "$cmd" in
  list)
    [ -f "$reg" ] && cat "$reg" || echo "열린 pane 이 없습니다."
    exit 0
    ;;
  close)
    [ -n "${1:-}" ] || { echo "사용법: pane.sh close <이름>" >&2; exit 1; }
    _close "$1"; echo "닫았습니다: $1"; exit 0
    ;;
  close-all)
    if [ -f "$reg" ]; then
      while IFS=$'\t' read -r n _ _; do _close "$n"; done <"$reg"
      rm -f "$reg"
    fi
    _sweep
    echo "다 거뒀습니다."; exit 0
    ;;
  sweep) _sweep; exit 0 ;;
  open) ;;
  *) echo "사용법: pane.sh {open|close|close-all|sweep|list}" >&2; exit 1 ;;
esac

name="${1:-}"; shift 2>/dev/null
[ -n "$name" ] || { echo "사용법: pane.sh open <이름> [옵션…] -- <명령…>" >&2; exit 1; }

dir=right; of=""; pct=50
while [ $# -gt 0 ]; do
  case "$1" in
    --right | --left | --top | --bottom) dir="${1#--}"; shift ;;
    --of) of=$2; shift 2 ;;
    --percent) pct=$2; shift 2 ;;
    --) shift; break ;;
    *) break ;;
  esac
done
[ $# -gt 0 ] || { echo "실행할 명령이 없습니다." >&2; exit 1; }

target="$self"
if [ -n "$of" ]; then
  target=$(_id_of "$of")
  [ -n "$target" ] || { echo "그런 pane 이 없습니다: $of" >&2; exit 1; }
fi

_close "$name"

if [ -n "${TMUX:-}" ]; then
  case "$dir" in
    right) flags=(-h) ;;
    left) flags=(-h -b) ;;
    bottom) flags=(-v) ;;
    top) flags=(-v -b) ;;
  esac
  id=$(tmux split-window -t "$target" "${flags[@]}" -p "$pct" -P -F '#{pane_id}' -c "$root" "$*") || exit 1
  kind=tmux
  tmux select-pane -t "%${self#%}" 2>/dev/null
elif command -v wezterm >/dev/null 2>&1; then
  id=$(wezterm cli split-pane --pane-id "$target" "--$dir" --percent "$pct" -- "$@") || exit 1
  kind=wez
  wezterm cli activate-pane --pane-id "$self" 2>/dev/null
else
  echo "tmux 도 wezterm 도 아닙니다." >&2
  exit 1
fi

printf '%s\t%s\t%s\n' "$name" "$kind" "$id" >>"$reg"
echo "열었습니다: $name ($id)"
