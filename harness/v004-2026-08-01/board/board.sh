#!/usr/bin/env bash
# 워크플로 상태판. pane 하나가 한 섹션을 그린다.
#
#   board.sh stages     단계 진행 (분기·게이트 포함)
#   board.sh menu       돌릴 수 있는 워크플로 목록 (놀고 있을 때 stages 가 이걸로 바뀐다)
#   board.sh actors     지금 붙어 있는 것들
#   board.sh log        진행 로그
#   board.sh all        셋을 한 pane 에
#
# 상태 파일만 읽는다 — 누가 무엇을 돌리는지 모른다.
#   $FLOW_DIR/$FLOW_RUN.state   지금 어떤가
#   $FLOW_DIR/$FLOW_RUN.log     무슨 일이 있었나

set -u
MODE="${1:-all}"
FLOW_DIR="${FLOW_DIR:-${TMPDIR:-/tmp}/flow}"
FLOW_RUN="${2:-${FLOW_RUN:-}}"
HARNESS="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"   # 이 하네스 버전
REPO="$(cd "$HARNESS/../.." && pwd)"
TREES="${HARNESS_TREES:-$REPO/../.heymoa-trees}"

_board_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=style.sh
source "$_board_dir/style.sh"
# shellcheck source=sections.sh
source "$_board_dir/sections.sh"

resize() { ROWS=$(tput lines 2>/dev/null || echo 24); }
resize
trap resize WINCH

# 세션이 워크플로를 돌리고 있으면 그쪽으로 따라간다.
# hook은 pane 단위로, 러너는 이름 단위로 상태를 써서 자리가 갈리는데,
# 러너가 세션 상태에 `meta flow <이름> <디렉터리>` 한 줄을 남겨 둔다.
# stages 는 그 줄을 따라가고 나머지 섹션은 세션 자리를 그대로 본다.
# 러너가 죽으면 링크가 남습니다(`pkill`, 터미널 종료). 살아 있는 것만 따라갑니다.
# 죽은 것을 가리키면 화면이 끝난 실행을 영원히 "도는 중" 으로 보여줍니다.
follow_flow() {
  local f=$FLOW_DIR/$1.state line dir name sf age
  [ -f "$f" ] || return 1
  while IFS= read -r line; do
    name=${line%%$'\t'*}; dir=${line#*$'\t'}
    sf="$dir/$name.state"
    [ -f "$sf" ] || continue
    # 상태가 아직 running 인데 한참 안 갱신됐으면 죽은 것입니다
    if grep -q '^meta	status	running' "$sf" 2>/dev/null; then
      age=$(( $(date +%s) - $(awk -F'\t' '$1=="meta"&&$2=="updated"{print $3}' "$sf" 2>/dev/null || echo 0) ))
      [ "$age" -gt 90 ] && continue
    fi
    printf '%s\t%s' "$name" "$dir"
    return 0
  done < <(awk -F'\t' '$1=="meta" && $2=="flow"{print $3"\t"$4}' "$f" 2>/dev/null)
  return 1
}

# 실행 이름을 안 주면 가장 최근에 갱신된 것을 따라간다.
# (한 상태 디렉터리에 파이프라인 여러 개가 동시에 돌 수 있다)
find_run() {
  [ -n "$FLOW_RUN" ] && { printf '%s' "$FLOW_RUN"; return; }
  local newest="" f b
  for f in "$FLOW_DIR"/*.state; do
    [ -e "$f" ] || continue
    if [ -z "$newest" ] || [ "$f" -nt "$newest" ]; then newest=$f; fi
  done
  [ -n "$newest" ] || return 0
  b=${newest##*/}
  printf '%s' "${b%.state}"
}

# --- 루프 ------------------------------------------------------------------

while :; do
  frame=$(((frame + 1) % 10))
  sp="${SPIN[$frame]}"
  run=$(find_run)
  f="$FLOW_DIR/$run.state"

  # 워크플로가 도는 중이면 단계는 그쪽 파일에서 읽는다
  sf=$f
  if link=$(follow_flow "$run"); then
    sf="${link#*$'\t'}/${link%%$'\t'*}.state"
    [ -f "$sf" ] || sf=$f
  fi

  out="${EL}"$'\n'
  if [ -z "$run" ]; then
    out+="  ${DIM}대기 중…${N}${EL}"$'\n'
  else
    case "$MODE" in
      menu) out+=$(sec_menu) ;;
      cards) out+=$(sec_cards "$f" "${3:-CARDS}") ;;
      par) out+=$(sec_par) ;;
      stages) out+=$(sec_stages "$sf") ;;
      actors | agents) out+=$(sec_actors "$f") ;;
      log) out+=$(sec_log "$run") ;;
      all)
        out+=$(sec_stages "$sf")
        out+="${EL}"$'\n'
        out+=$(sec_actors "$f")
        out+=$(sec_links "$f")
        ;;
      *) out+="  usage: board.sh [stages|menu|cards|par|actors|log|all] [실행이름]" ;;
    esac
  fi

  printf '%s%s\n\033[J' "$HOME_" "$out"

  # pane 은 자기 tty 를 가지므로 키를 받을 수 있습니다. 목록에서 번호를 누르면 돕니다.
  # 게이트 답은 여기서 받지 않습니다 — 그건 대화창의 몫입니다
  key=""
  read -rsn1 -t 0.12 key 2>/dev/null || true
  # 목록을 안 그리는 pane 에서는 번호가 아무 뜻이 없습니다. 받으면 옆 pane 의
  # 번호로 엉뚱한 워크플로가 돕니다
  [ "$MODE" = menu ] || key=""
  case "$key" in
    [1-9])
      # 그린 목록 그대로를 씁니다. 여기서 다시 찾으면 순서가 갈리고,
      # 사람이 본 번호와 도는 것이 달라집니다
      pick="${MENU[$((key - 1))]:-}"
      if [ -z "$pick" ]; then
        MENU_MSG="그런 번호가 없습니다"
      else
        issue=""
        if [ -f "$HARNESS/workflows/$pick/needs-issue" ]; then
          printf '\r%s  %s · 이슈 키 (그냥 Enter 면 취소): ' "$EL" "$pick"
          read -r issue
          issue=$(printf '%s' "$issue" | tr -d '[:space:]' | tr 'a-z' 'A-Z')
        fi
        if [ -f "$HARNESS/workflows/$pick/needs-issue" ] && [ -z "$issue" ]; then
          MENU_MSG="취소했습니다"
        else
          MENU_MSG="$pick 시작 ${issue}"
          ( cd "$REPO" && nohup "$HARNESS/bin/flow" "$pick" ${issue:+"$issue"} >/dev/null 2>&1 & )
        fi
      fi
      ;;
    q) break ;;
  esac
done
