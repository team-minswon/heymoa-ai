#!/usr/bin/env bash
# wf — 단계 스크립트를 순차 실행하고 그 진행을 wezterm 에 보고한다.
#
# 파이프라인은 디렉터리다. 단계 하나가 실행 파일 하나다.
#
#   .wf/stages/
#     10-checkout.sh
#     20-build.sh
#     30-test.sh
#     40-deploy.sh
#
# 단계는 자기 성질을 파일 안에 갖는다. 별도 설정 파일이 없다.
#
#   #!/usr/bin/env bash
#   # wf:desc    이미지 빌드
#   # wf:on_ok   30-test        성공하면 여기로 (없으면 다음 번호)
#   # wf:on_fail 90-rollback    실패하면 여기로 (없으면 중단)
#   # wf:gate    human          실행 전에 사람이 통과시켜야 한다
#   # wf:retry   2
#
# 단계 안에서 쓸 수 있는 것:
#   wf_log <메시지>        진행 로그
#   wf_actor <이름> <상태> 지금 붙어 있는 것 (컨테이너·워커·에이전트)
#   wf_goto <단계>         런타임 분기. 선언된 on_ok/on_fail 을 덮는다
#   wf_note <메모>         현재 단계 줄에 붙는 짧은 메모
#
# 의존성은 printf(셸 내장)와 base64(coreutils)뿐이다. jq 를 쓰지 않는다.
# wezterm 이 없으면 상태 파일만 남고 나머지는 조용히 통과한다.

WF_DIR="${WF_DIR:-${TMPDIR:-/tmp}/wf}"
WF_RUN="${WF_RUN:-run}"

# --- 내부 ------------------------------------------------------------------

_wf_file() { printf '%s/%s.state' "$WF_DIR" "$WF_RUN"; }
_wf_now() { date +%s; }

# 출력 대상: stdout 이 tty 면 그쪽, 아니면 /dev/tty.
# 리다이렉션 실패는 명령 실행 전에 나므로 `2>/dev/null` 이 안 먹는다.
# 서브셸로 감싸야 tty 가 없는 환경(cron·CI·파이프)에서 조용히 지나간다.
_wf_out() {
  if [ -t 1 ]; then
    printf '%s' "$1"
  else
    (printf '%s' "$1" >/dev/tty) 2>/dev/null || true
  fi
}

# tmux / screen passthrough.
_wf_wrap() {
  local inner=$1
  if [ -n "${TMUX:-}" ]; then
    printf '\033Ptmux;%s\033\\' "${inner//$'\033'/$'\033\033'}"
  elif [ "${TERM:-}" != "${TERM#screen}" ]; then
    printf '\033P%s\033\\' "$inner"
  else
    printf '%s' "$inner"
  fi
}

# "바뀌었다" 신호. 값이 아니라 인터럽트다 — 플러그인은 이걸 받고 파일을 읽는다.
_wf_tick() {
  command -v base64 >/dev/null 2>&1 || return 0
  local payload seq
  payload=$(printf '%s:%s' "$WF_RUN" "$(_wf_now)" | base64 | tr -d '\n')
  seq=$(printf '\033]1337;SetUserVar=wf_tick=%s\007' "$payload")
  _wf_out "$(_wf_wrap "$seq")"
}

# 기존 줄은 제자리에서 바꾼다. 지우고 끝에 붙이면 단계가 정의 순서가 아니라
# 갱신 순서로 늘어서서 보드가 뒤죽박죽이 된다.
_wf_put() {
  local kind=$1 key=$2
  shift 2
  local f tmp rest found=0
  f=$(_wf_file)
  mkdir -p "$WF_DIR" 2>/dev/null || return 0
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
    printf 'meta\tupdated\t%s\n' "$(_wf_now)"
  } >"$tmp" 2>/dev/null || return 0

  mv -f "$tmp" "$f" 2>/dev/null || rm -f "$tmp" 2>/dev/null
  _wf_tick
}

_wf_drop() { # _wf_drop <종류> <키>
  local f tmp
  f=$(_wf_file)
  [ -f "$f" ] || return 0
  tmp="${f}.$$"
  grep -v "^$1	$2	" "$f" >"$tmp" 2>/dev/null
  mv -f "$tmp" "$f" 2>/dev/null || rm -f "$tmp" 2>/dev/null
  _wf_tick
}

# --- 파이프라인 정의 읽기 ---------------------------------------------------

# 단계 파일 목록 (번호순). $1 은 stages 디렉터리
wf_stage_files() {
  local d="${1:-$WF_STAGES}"
  [ -d "$d" ] || return 0
  for f in "$d"/*; do
    [ -f "$f" ] && [ -x "$f" ] && printf '%s\n' "$f"
  done
}

# 파일명 → 단계 이름 (확장자와 경로를 뗀다). 번호 접두는 남긴다 — 순서가 보인다.
wf_stage_name() {
  local b=${1##*/}
  printf '%s' "${b%.*}"
}

# 스크립트 헤더에서 `# wf:<키> <값>` 을 읽는다.
wf_meta_of() { # wf_meta_of <파일> <키>
  awk -v want="$2" '
    /^#[[:space:]]*wf:/ {
      sub(/^#[[:space:]]*wf:/, "")
      key = $1
      sub(/^[^[:space:]]+[[:space:]]*/, "")
      if (key == want) { print; exit }
      next                     # sub 이 $0 를 바꿨다. 아래 규칙에 흘리면 안 된다
    }
    !/^#/ && NF { exit }        # 헤더 블록이 끝나면 그만 본다
  ' "$1" 2>/dev/null
}

# 값의 첫 낱말만. 분기 대상·게이트·재시도처럼 값이 한 낱말인 헤더에 쓴다.
# 이걸 안 거치면 `# wf:on_ok end   여기서 끝` 의 설명까지 값이 된다.
wf_meta_word() {
  local v
  v=$(wf_meta_of "$1" "$2")
  printf '%s' "${v%%[[:space:]]*}"
}

# --- 공개 함수 --------------------------------------------------------------

# wf_init [이름] [--label "…"] [--stages-dir .wf/stages]
wf_init() {
  local label="" sdir="${WF_STAGES:-}"
  [ $# -gt 0 ] && case "$1" in --*) ;; *) WF_RUN=$1; shift ;; esac
  while [ $# -gt 0 ]; do
    case "$1" in
      --label) label=$2; shift 2 ;;
      --stages-dir) sdir=$2; shift 2 ;;
      *) shift ;;
    esac
  done
  [ -n "$sdir" ] && WF_STAGES=$sdir

  mkdir -p "$WF_DIR" 2>/dev/null || return 0
  local f
  f=$(_wf_file)
  : >"$f" 2>/dev/null || return 0

  {
    printf 'meta\tname\t%s\n' "$WF_RUN"
    printf 'meta\tlabel\t%s\n' "${label:-$WF_RUN}"
    printf 'meta\tstatus\trunning\n'
    printf 'meta\tstarted\t%s\n' "$(_wf_now)"
    [ -n "${WEZTERM_PANE:-}" ] && printf 'meta\tpane\t%s\n' "$WEZTERM_PANE"
    # 선언된 단계를 전부 pending 으로 깔아둔다 — 앞으로 무엇이 남았는지 보인다
    local file name desc
    while IFS= read -r file; do
      [ -n "$file" ] || continue
      name=$(wf_stage_name "$file")
      desc=$(wf_meta_of "$file" desc)
      printf 'stage\t%s\tpending\t0\t%s\n' "$name" "$desc"
    done < <(wf_stage_files "${WF_STAGES:-}")
    printf 'meta\tupdated\t%s\n' "$(_wf_now)"
  } >>"$f" 2>/dev/null

  _wf_tick
  export WF_RUN WF_DIR WF_STAGES
  wf_log "시작 · ${label:-$WF_RUN}"
}

# wf_stage <이름> <상태> [초] [메모]
wf_stage() {
  if [ -n "${4:-}" ]; then
    _wf_put stage "$1" "${2:-running}" "${3:-0}" "$4"
  else
    _wf_put stage "$1" "${2:-running}" "${3:-0}"
  fi
  [ "${2:-}" = "running" ] && _wf_put meta stage "$1"
  return 0
}

# wf_note <메모>  — 지금 도는 단계에 붙는 짧은 메모.
# stage 줄이 아니라 별도 줄에 둔다. stage 줄은 러너가 초 단위로 덮어쓰므로
# 거기 쓰면 메모가 다음 갱신에 지워진다.
wf_note() {
  [ -n "${WF_STAGE:-}" ] || return 0
  _wf_put note "$WF_STAGE" "$*"
}

# wf_actor <이름> <상태> [초]  — 지금 이 단계를 잡고 있는 것
wf_actor() { _wf_put actor "$1" "${2:-running}" "${3:-0}"; }
wf_actor_clear() { _wf_drop actor "$1"; }

# wf_goto <단계>  — 런타임 분기. 선언된 on_ok/on_fail 을 덮는다.
wf_goto() {
  _wf_put meta goto "$1"
  wf_log "→ $1 로 분기"
}

# wf_gate <물음> [선택지…]  — 사람을 부른다. 러너가 여기서 멈춘다.
# 선택지를 주면 객관식이고, 안 주면 서술식이다. 예/아니오만 물을 수 있으면
# 갈림길에서 "둘 다 아니고 다시"를 말할 방법이 없다.
wf_gate() {
  local stage="${WF_STAGE:-gate}"
  local reason="${1:-사람 확인이 필요합니다}" opts=""
  [ $# -gt 0 ] && shift
  if [ $# -gt 0 ]; then
    opts=$(printf '%s|' "$@")
    opts=${opts%|}
  fi
  _wf_put gate "$stage" "$reason" "$opts"
  _wf_put stage "$stage" gate 0
  _wf_put meta status gate
  _wf_put meta stage "$stage"
  wf_log "⏸ $stage — $reason"
}

# 게이트에 답을 넣는다. 상태 정리는 러너가 한다 — 승인 경로가 여럿이어도
# 뒷정리가 한 곳이어야 어긋나지 않는다.
#   wf_gate_pass [실행이름] [답]   실행이름을 생략하면 게이트가 걸린 것을 찾는다
# 답은 판정자에게 `WF_ANSWER` 로 돌아간다. 비우면 그냥 통과다.
wf_gate_pass() {
  local run="${1:-}" answer="${2:-}"
  if [ -z "$run" ]; then
    local f b
    for f in "$WF_DIR"/*.state; do
      [ -e "$f" ] || continue
      if grep -q '^gate	' "$f" 2>/dev/null; then
        b=${f##*/}
        run=${b%.state}
        break
      fi
    done
  fi
  [ -n "$run" ] || { echo "대기 중인 게이트가 없습니다." >&2; return 1; }
  printf '%s' "$answer" >"$WF_DIR/$run.pass" 2>/dev/null
  echo "답했습니다: $run${answer:+ — $answer}"
}

# wf_log <메시지>  — 사람이 읽는 진행 기록.
# 상태는 "지금 어떤가"고 로그는 "무슨 일이 있었나"다. 단계 갱신마다 자동으로
# 남기지 않는다 — 초 단위로 갱신되면 로그가 폭주한다.
wf_log() {
  mkdir -p "$WF_DIR" 2>/dev/null || return 0
  printf '%s\t%s\t%s\n' "$(date +%H:%M:%S)" "${WF_STAGE:-·}" "$*" \
    >>"$WF_DIR/$WF_RUN.log" 2>/dev/null || true
}

# wf_link <라벨> <url>
wf_link() { _wf_put link "$1" "$2"; }

# wf_meta <키> <값>
wf_meta() { _wf_put meta "$1" "$2"; }

wf_done() {
  _wf_put meta status "${1:-ok}"
  _wf_put meta finished "$(_wf_now)"
  wf_log "끝 · ${1:-ok}"
}

# 명령을 감싸 실행하고 단계 상태를 자동 보고한다.
#   wf_run build -- docker build .
wf_run() {
  local name=$1
  shift
  [ "${1:-}" = "--" ] && shift
  local t0 t1 rc
  t0=$(_wf_now)
  wf_stage "$name" running
  if "$@"; then rc=0; else rc=$?; fi
  t1=$(_wf_now)
  if [ $rc -eq 0 ]; then
    wf_stage "$name" ok "$((t1 - t0))"
    wf_log "✓ $name ($((t1 - t0))s)"
  else
    wf_stage "$name" fail "$((t1 - t0))"
    wf_log "✗ $name ($((t1 - t0))s, exit $rc)"
    _wf_out $'\a'
  fi
  return $rc
}

wf_clear() {
  rm -f "$WF_DIR/$WF_RUN.state" "$WF_DIR/$WF_RUN.log" "$WF_DIR/$WF_RUN.pass" 2>/dev/null
  mkdir -p "$WF_DIR" 2>/dev/null
}
