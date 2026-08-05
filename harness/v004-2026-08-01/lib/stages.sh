#!/usr/bin/env bash
# 파이프라인 정의를 읽습니다. 단계 하나가 실행 파일 하나이고,
# 자기 성질을 파일 안의 `# flow:<키> <값>` 주석으로 갖습니다.
#
# 별도 설정 파일을 두지 않는 이유는 단계를 옮길 때 두 곳을 고치게 되기 때문입니다.


# 단계 파일 목록 (번호순). $1 은 stages 디렉터리
flow_stage_files() {
  local d="${1:-$FLOW_STAGES}"
  [ -d "$d" ] || return 0
  for f in "$d"/*; do
    [ -f "$f" ] && [ -x "$f" ] && printf '%s\n' "$f"
  done
}

# 파일명 → 단계 이름 (확장자와 경로를 뗀다). 번호 접두는 남긴다 — 순서가 보인다.
flow_stage_name() {
  local b=${1##*/}
  printf '%s' "${b%.*}"
}

# 스크립트 헤더에서 `# flow:<키> <값>` 을 읽는다.
flow_meta_of() { # flow_meta_of <파일> <키>
  awk -v want="$2" '
    /^#[[:space:]]*flow:/ {
      sub(/^#[[:space:]]*flow:/, "")
      key = $1
      sub(/^[^[:space:]]+[[:space:]]*/, "")
      if (key == want) { print; exit }
      next                     # sub 이 $0 를 바꿨다. 아래 규칙에 흘리면 안 된다
    }
    !/^#/ && NF { exit }        # 헤더 블록이 끝나면 그만 본다
  ' "$1" 2>/dev/null
}

# 값의 첫 낱말만. 분기 대상·게이트·재시도처럼 값이 한 낱말인 헤더에 쓴다.
# 이걸 안 거치면 `# flow:on_ok end   여기서 끝` 의 설명까지 값이 된다.
flow_meta_word() {
  local v
  v=$(flow_meta_of "$1" "$2")
  printf '%s' "${v%%[[:space:]]*}"
}

