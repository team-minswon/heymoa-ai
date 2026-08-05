#!/usr/bin/env bash
# 섹션 하나가 pane 하나입니다. 상태 파일만 읽고 아무것도 안 바꿉니다.

# --- 섹션 ------------------------------------------------------------------

# 놀고 있을 때 무엇을 돌릴 수 있는지. 빈 진행률을 보여주는 것보다 쓸모 있다.
# 단계는 자기 것이거나 `extends` 가 가리키는 워크플로 것입니다
_menu_pipe() {
  local d=$1
  [ -f "$d/extends" ] && d="$d/../$(head -n1 "$d/extends")"
  (cd "$d" 2>/dev/null && pwd)
}

sec_menu() {
  local out="" d name n about last n_all=0 pipe
  MENU=()
  out+="  ${LAV}${B}WORKFLOWS${N}${EL}"$'\n'
  out+="  ${DIM}────────────────────${N}${EL}"$'\n'
  # 슬래시를 떼고 정렬합니다. 붙은 채로는 `work-an-issue-auto/` 가
  # `work-an-issue/` 보다 앞서서, 목록 순서가 `flow` 것과 갈립니다
  for d in $(printf "%s\n" "$HARNESS"/workflows/*/ | sed 's|/$||' | sort); do
    pipe=$(_menu_pipe "${d%/}")
    [ -d "$pipe/stages" ] || continue
    name=${d%/}; name=${name##*/}
    n_all=$((n_all + 1))
    n=$(find "$pipe/stages" -maxdepth 1 -type f -perm -u+x 2>/dev/null | wc -l | tr -d ' ')
    about=$(head -n1 "${d}about" 2>/dev/null)
    MENU+=("$name")
    out+="  ${DIM}${n_all}${N} ${SILV}${B}${name}${N} ${DIM}${n}단계${N}"
    # 지난 실행이 어떻게 끝났나. 어제 깨진 것이 목록에 보여야 다시 안 밟는다
    last=$(field "$(dirname "$FLOW_DIR")/$name/$name.state" meta status)
    case "$last" in
      ok) out+=" ${SAGE}✓${N}" ;;
      fail) out+=" ${ROSE}✗${N}" ;;
      gate) out+=" ${LAV}⏸${N}" ;;
      running) out+=" ${GOLD}${sp}${N}" ;;
    esac
    out+="${EL}"$'\n'
    [ -n "$about" ] && out+="    ${DIM}${about}${N}${EL}"$'\n'
  done
  ((n_all == 0)) && out+="  ${DIM}아직 없음${N}${EL}"$'\n'
  out+="${EL}"$'\n'
  out+="  ${DIM}번호를 누르면 돕니다${N}${EL}"$'\n'
  [ -n "${MENU_MSG:-}" ] && out+="  ${GOLD}${MENU_MSG}${N}${EL}"$'\n'
  printf '%s' "$out"
}

# 워크트리에서 도는 것들. 무인 워크플로는 pane 을 안 쓰므로 여기서만 보입니다.
# 상태 파일이 진실이라 화면 없이도 다 남고, 이 섹션이 그것을 모아 그립니다.
sec_par() {
  local out="" f name st stage dur n=0
  out+="  ${LAV}${B}PARALLEL${N}${EL}"$'\n'
  out+="  ${DIM}────────────────────${N}${EL}"$'\n'
  for f in "$TREES"/*/.harness/runs/*/*.state; do
    [ -e "$f" ] || continue
    name=${f##*/}; name=${name%.state}
    # 세션 상태(숫자 이름)는 워크플로가 아닙니다
    case "$name" in [0-9]* | ????????) continue ;; esac
    st=$(field "$f" meta status)
    stage=$(awk -F'\t' '$1=="stage" && $3=="running"{print $2; exit}' "$f" 2>/dev/null)
    dur=$(awk -F'\t' '$1=="stage" && $3=="running"{print $4; exit}' "$f" 2>/dev/null)
    n=$((n + 1))
    out+="  $(mark_of "$st") $(col_of "$st")${name}${N}"
    [ -n "$stage" ] && out+=" ${DIM}${stage}${N}"
    [ -n "$dur" ] && [ "$dur" != 0 ] && out+=" ${DIM}$(secs_fmt "$dur")${N}"
    out+="${EL}"$'\n'
  done
  ((n == 0)) && out+="  ${DIM}없음${N}${EL}"$'\n'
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

# 워크플로가 자기 화면을 짤 때 쓰는 자유 섹션.
# 상태 파일의 `card` 줄을 그립니다. 무엇을 담을지는 그 워크플로가 정합니다.
sec_cards() {
  local f=$1 title=${2:-CARDS} out="" kind key body mark n=0
  out+="  ${LAV}${B}${title}${N}${EL}"$'\n'
  out+="  ${DIM}────────────────────${N}${EL}"$'\n'
  if [ -f "$f" ]; then
    while IFS=$'\t' read -r kind key body mark; do
      [ "$kind" = "card" ] || continue
      n=$((n + 1))
      out+="  ${STEEL}${B}${key}${N} ${SILV}${body}${N}${EL}"$'\n'
      [ -n "${mark:-}" ] && out+="    ${DIM}${mark}${N}${EL}"$'\n'
    done <"$f"
  fi
  ((n == 0)) && out+="  ${DIM}아직 없음${N}${EL}"$'\n'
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

# 아직 안 끝난 도구 호출. 로그는 시작만 찍으므로 이것이 없으면
# 오래 걸리는 호출과 죽은 호출이 화면에서 똑같이 멈춰 보인다.
sec_live() {
  local dir=$1 out="" f who what t0 now
  [ -d "$dir" ] || return 0
  now=$(date +%s)
  for f in "$dir"/*; do
    [ -f "$f" ] || continue
    IFS=$'\t' read -r who what t0 <"$f" || continue
    out+="  ${LAV}⠙${N} ${STEEL}${who}${N} ${SILV}${what}${N}"
    out+=" ${DIM}$(secs_fmt $((now - ${t0:-now})))${N}${EL}"$'\n'
  done
  printf '%s' "$out"
}

# 진행 로그. tail -f 를 안 쓰는 이유: 실행이 바뀌면 따라가야 하고 마크에 색을 입힌다.
sec_log() {
  local run=$1 out="" body="" n=0 ts stage msg mark
  local file="$FLOW_DIR/$run.log"
  local live room
  live=$(sec_live "$FLOW_DIR/tools")
  room=$((ROWS - 4 - $(printf '%s' "$live" | grep -c .)))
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
  printf '%s%s%s' "$out" "$body" "$live"
}

