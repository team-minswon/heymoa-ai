#!/usr/bin/env bash
# 실행 하나의 상태를 파일에 씁니다. 지금 어떤가와 무슨 일이 있었나 두 가지입니다.
#
#   $FLOW_DIR/$FLOW_RUN.state   지금 어떤가 (덮어쓴다)
#   $FLOW_DIR/$FLOW_RUN.log     무슨 일이 있었나 (쌓는다)
#
# 상태 줄은 `종류 \t 키 \t 값…` 세 칸 이상입니다. 종류는 일곱입니다.
#   meta   실행 자체의 것        stage  단계 하나
#   actor  지금 붙어 있는 것     note   단계에 붙는 짧은 메모
#   gate   사람을 기다리는 물음  link   사람이 열어볼 주소
#   card   워크플로가 띄우는 것
#
# 도는 도구 호출은 여기 안 넣습니다. `$FLOW_DIR/tools/<id>` 파일 하나가 호출 하나입니다.
#
# 의존성은 셸 내장뿐입니다. jq 를 쓰지 않습니다.

FLOW_DIR="${FLOW_DIR:-${TMPDIR:-/tmp}/flow}"
FLOW_RUN="${FLOW_RUN:-run}"

_flow_file() { printf '%s/%s.state' "$FLOW_DIR" "$FLOW_RUN"; }
_flow_now() { date +%s; }

_flow_put() {
  local kind=$1 key=$2
  shift 2
  local f tmp rest found=0
  f=$(_flow_file)
  mkdir -p "$FLOW_DIR" 2>/dev/null || return 0
  tmp="${f}.$$"

  rest=""
  for a in "$@"; do rest+=$'\t'"$a"; done

  {
    if [ -f "$f" ]; then
      while IFS= read -r line || [ -n "$line" ]; do
        case "$line" in
          "$kind	$key	"* | "$kind	$key")
            printf '%s\t%s%s\n' "$kind" "$key" "$rest"
            found=1
            continue
            ;;
          "meta	updated	"*) continue ;;
        esac
        printf '%s\n' "$line"
      done <"$f"
    fi
    [ "$found" -eq 0 ] && printf '%s\t%s%s\n' "$kind" "$key" "$rest"
    printf 'meta\tupdated\t%s\n' "$(_flow_now)"
  } >"$tmp" 2>/dev/null || return 0

  mv -f "$tmp" "$f" 2>/dev/null || rm -f "$tmp" 2>/dev/null
  _flow_tick
}

_flow_drop() { # _flow_drop <종류> <키>
  local f tmp
  f=$(_flow_file)
  [ -f "$f" ] || return 0
  tmp="${f}.$$"
  grep -v "^$1	$2	" "$f" >"$tmp" 2>/dev/null
  mv -f "$tmp" "$f" 2>/dev/null || rm -f "$tmp" 2>/dev/null
  _flow_tick
}

# --- 공개 함수 --------------------------------------------------------------

# flow_init [이름] [--label "…"] [--stages-dir <단계 폴더>]
flow_init() {
  local label="" sdir="${FLOW_STAGES:-}"
  [ $# -gt 0 ] && case "$1" in --*) ;; *) FLOW_RUN=$1; shift ;; esac
  while [ $# -gt 0 ]; do
    case "$1" in
      --label) label=$2; shift 2 ;;
      --stages-dir) sdir=$2; shift 2 ;;
      *) shift ;;
    esac
  done
  [ -n "$sdir" ] && FLOW_STAGES=$sdir

  # 여기서만 크게 실패합니다. `_flow_put` 은 hook 에서도 불리므로 조용히 지나가야
  # 하는데, 그 조용함이 `FLOW_DIR` 이 깨진 것을 오래 감췄습니다. 파이프라인은 도는데
  # 화면과 판정이 아무것도 못 보는 상태였습니다. 시작할 때 한 번은 소리를 냅니다
  mkdir -p "$FLOW_DIR" || { echo "상태 폴더를 못 만듭니다: $FLOW_DIR" >&2; return 1; }
  # 판을 새로 까는 자리입니다. 도중에 죽어 남은 호출 파일도 여기서 걷습니다
  rm -rf "$(_flow_tools)" 2>/dev/null
  local f
  f=$(_flow_file)
  : >"$f" || { echo "상태 파일을 못 씁니다: $f" >&2; return 1; }

  {
    printf 'meta\tname\t%s\n' "$FLOW_RUN"
    printf 'meta\tlabel\t%s\n' "${label:-$FLOW_RUN}"
    printf 'meta\tstatus\trunning\n'
    printf 'meta\tstarted\t%s\n' "$(_flow_now)"
    [ -n "${WEZTERM_PANE:-}" ] && printf 'meta\tpane\t%s\n' "$WEZTERM_PANE"
    # 선언된 단계를 전부 pending 으로 깔아둔다 — 앞으로 무엇이 남았는지 보인다
    local file name desc
    while IFS= read -r file; do
      [ -n "$file" ] || continue
      name=$(flow_stage_name "$file")
      desc=$(flow_meta_of "$file" desc)
      printf 'stage\t%s\tpending\t0\t%s\n' "$name" "$desc"
    done < <(flow_stage_files "${FLOW_STAGES:-}")
    printf 'meta\tupdated\t%s\n' "$(_flow_now)"
  } >>"$f" 2>/dev/null

  _flow_tick
  export FLOW_RUN FLOW_DIR FLOW_STAGES
  flow_log "시작 · ${label:-$FLOW_RUN}"
}

# flow_stage <이름> <상태> [초] [메모]
flow_stage() {
  if [ -n "${4:-}" ]; then
    _flow_put stage "$1" "${2:-running}" "${3:-0}" "$4"
  else
    _flow_put stage "$1" "${2:-running}" "${3:-0}"
  fi
  [ "${2:-}" = "running" ] && _flow_put meta stage "$1"
  return 0
}

# flow_note <메모>  — 지금 도는 단계에 붙는 짧은 메모.
# stage 줄이 아니라 별도 줄에 둔다. stage 줄은 러너가 초 단위로 덮어쓰므로
# 거기 쓰면 메모가 다음 갱신에 지워진다.
flow_note() {
  [ -n "${FLOW_STAGE:-}" ] || return 0
  _flow_put note "$FLOW_STAGE" "$*"
}

# flow_actor <이름> <상태> [초]  — 지금 이 단계를 잡고 있는 것
flow_actor() { _flow_put actor "$1" "${2:-running}" "${3:-0}"; }

# flow_goto <단계>  — 런타임 분기. 선언된 on_ok/on_fail 을 덮는다.
flow_goto() {
  _flow_put meta goto "$1"
  flow_log "→ $1 로 분기"
}

# flow_log <말>  — 무슨 일이 있었나. 화면의 진행 칸이 이것을 읽는다.
flow_log() {
  mkdir -p "$FLOW_DIR" 2>/dev/null || return 0
  printf '%s\t%s\t%s\n' "$(date +%H:%M:%S)" "${FLOW_STAGE:-·}" "$*" \
    >>"$FLOW_DIR/$FLOW_RUN.log" 2>/dev/null || true
}

# flow_card <키> <내용> [덧말]  — 워크플로가 자기 화면에 띄우는 것.
# 진행률로 표현 안 되는 것을 담는다. 후보 목록·근거·발견 같은 것이다.
flow_card() { _flow_put card "$1" "$2" "${3:-}"; }

# flow_tool <id> <누가> <무엇>  — 지금 도는 도구 호출.
# 로그는 시작만 남기므로, 이게 없으면 오래 걸리는 호출과 죽은 호출이 화면에서 같습니다.
#
# 상태 파일이 아니라 호출 하나가 파일 하나입니다. hook 은 병렬로 돌고
# `_flow_put` 은 통째로 읽어 통째로 쓰므로, 여기 섞으면 늦게 쓴 쪽이 앞의 갱신을 지웁니다.
_flow_tools() { printf '%s/tools' "$FLOW_DIR"; }
flow_tool() {
  mkdir -p "$(_flow_tools)" 2>/dev/null || return 0
  printf '%s\t%s\t%s\n' "$2" "$3" "$(_flow_now)" >"$(_flow_tools)/$1" 2>/dev/null || true
}
flow_tool_clear() { rm -f "$(_flow_tools)/$1" 2>/dev/null; }
# flow_tool_reset <세션>  — 그 세션 것만 지웁니다. 한 pane 에 세션이 여럿일 수 있어서,
# 통째로 지우면 자식 세션이 턴을 끝낼 때 부모가 도는 호출까지 화면에서 사라집니다.
flow_tool_reset() { rm -f "$(_flow_tools)/$1."* 2>/dev/null; }

# flow_link <라벨> <url>
flow_link() { _flow_put link "$1" "$2"; }

# flow_meta <키> <값>
flow_meta() { _flow_put meta "$1" "$2"; }

flow_done() {
  _flow_put meta status "${1:-ok}"
  _flow_put meta finished "$(_flow_now)"
  flow_log "끝 · ${1:-ok}"
}

# 명령을 감싸 실행하고 단계 상태를 자동 보고한다.
#   flow_run build -- docker build .
flow_run() {
  local name=$1
  shift
  [ "${1:-}" = "--" ] && shift
  local t0 t1 rc
  t0=$(_flow_now)
  flow_stage "$name" running
  if "$@"; then rc=0; else rc=$?; fi
  t1=$(_flow_now)
  if [ $rc -eq 0 ]; then
    flow_stage "$name" ok "$((t1 - t0))"
    flow_log "✓ $name ($((t1 - t0))s)"
  else
    flow_stage "$name" fail "$((t1 - t0))"
    flow_log "✗ $name ($((t1 - t0))s, exit $rc)"
    _flow_out $'\a'
  fi
  return $rc
}

flow_clear() {
  rm -f "$FLOW_DIR/$FLOW_RUN.state" "$FLOW_DIR/$FLOW_RUN.log" "$FLOW_DIR/$FLOW_RUN.pass" 2>/dev/null
  mkdir -p "$FLOW_DIR" 2>/dev/null
}
