#!/usr/bin/env bash
# 산출물이 계약을 지켰는지 보는 단언들. 직군의 `checks.sh`가 source 합니다.
#
# 판정은 전부 "셀 수 있는 것"입니다. 좋은 설계인지는 여기서 안 봅니다 — 그건
# 사람이나 판정 에이전트의 몫이고, 여기는 그 앞에서 형식을 거릅니다.

_FAIL=0

ok()   { printf '  ✓ %s\n' "$*"; }
bad()  { printf '  ✗ %s\n' "$*"; _FAIL=1; }
done_() { [ "$_FAIL" -eq 0 ] && printf '통과\n' || printf '거절\n'; return "$_FAIL"; }

have_file() {
  [ -f "$1" ] && ok "$2 있음" || bad "$2 없음: $1"
}

# `## <이름>` 절이 있나
have_section() {
  local file="$1" name="$2"
  grep -qE "^##+ +${name} *\$" "$file" 2>/dev/null && ok "「${name}」 절" || bad "「${name}」 절이 없음"
}

# 검사 넷. 한 파이프라인에서 직군마다 돌리면 47초짜리가 세 번 돕니다.
# 트리가 그대로면 결과도 그대로이므로 트리 해시로 캐시합니다.
_tree_id() {
  local staged dirty
  staged=$(git write-tree 2>/dev/null || git rev-parse HEAD 2>/dev/null || printf 'unknown')
  # `write-tree` 는 index 만 봅니다. **손대고 안 담은 것은 키에 안 들어갑니다.**
  # 앞 직군이 통과시킨 캐시가 다음 직군의 변경에도 그대로 답해서, 마지막 검사가
  # 새 코드를 한 번도 안 보고 지나갑니다
  dirty=$({ git diff; git status --porcelain --untracked-files=all; } 2>/dev/null |
    shasum 2>/dev/null | cut -c1-12)
  printf '%s-%s' "$staged" "${dirty:-0}"
}

verify_four() {
  local cache id
  id=$(_tree_id)
  cache="${FLOW_WORK:-${TMPDIR:-/tmp}}/verify-$id"
  # 빈 캐시는 없는 것으로 봅니다. 그대로 읽으면 "✗가 없다"가 되어 검사를 통째로 건너뜁니다
  if [ -s "$cache" ]; then
    cat "$cache"
    grep -q '^  ✗' "$cache" && return 1 || return 0
  fi

  local out="" rc=0
  _one() {
    if "${@:2}" >/dev/null 2>&1; then
      out+="  ✓ $1"$'\n'
    else
      out+="  ✗ $1 실패"$'\n'
      rc=1
    fi
  }
  _one "ruff" uv run ruff check .
  _one "포맷" uv run ruff format --check .
  _one "mypy" uv run mypy
  _one "lint-imports" uv run lint-imports --cache-dir .cache/import-linter
  _one "pytest" uv run pytest -q

  # 옆에 쓰고 옮깁니다. 쓰는 중에 죽으면 반쪽짜리 캐시가 남아 다음 실행이 그것을 믿습니다
  mkdir -p "$(dirname "$cache")" 2>/dev/null
  printf '%s' "$out" | tee "$cache.$$"
  mv -f "$cache.$$" "$cache" 2>/dev/null
  [ "$rc" -eq 0 ] || _FAIL=1
  return "$rc"
}

# 패턴이 최소 몇 번 나오나
at_least() {
  local file="$1" pat="$2" min="$3" what="$4" n
  n=$(grep -cE "$pat" "$file" 2>/dev/null || true)
  [ "${n:-0}" -ge "$min" ] && ok "${what} ${n}개" || bad "${what}이 ${n}개 (최소 ${min})"
}
