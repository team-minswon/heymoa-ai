#!/usr/bin/env bash
# 산출물이 계약을 지켰는지 보는 단언들. 직군의 `checks.sh`가 source 합니다.
#
# 판정은 전부 "셀 수 있는 것"입니다. 좋은 설계인지는 여기서 안 봅니다 — 그건
# 사람이나 판정 에이전트의 몫이고, 여기는 그 앞에서 형식을 거릅니다.

_FAIL=0

ok()   { printf '  ✓ %s\n' "$*"; }
bad()  { printf '  ✗ %s\n' "$*"; _FAIL=1; }
done_() { [ "$_FAIL" -eq 0 ] && printf '통과\n' || printf '거절\n'; return "$_FAIL"; }

# 이슈 폴더. 없으면 빈 문자열
issue_dir() {
  local repo
  repo=$(git rev-parse --show-toplevel 2>/dev/null) || return 1
  find "$repo/docs/issues" -maxdepth 1 -type d -name "$1-*" 2>/dev/null | head -1
}

have_file() {
  [ -f "$1" ] && ok "$2 있음" || bad "$2 없음: $1"
}

# `## <이름>` 절이 있나
have_section() {
  local file="$1" name="$2"
  grep -qE "^##+ +${name} *\$" "$file" 2>/dev/null && ok "「${name}」 절" || bad "「${name}」 절이 없음"
}

# 템플릿이 그 직군에게 요구한 절이 산출물에 전부 있나.
# 절 목록을 여기 적지 않는 이유: 적으면 템플릿과 검사가 갈라지고, 갈라지면
# 템플릿을 고쳐도 판정이 안 따라온다. 템플릿의 `<!-- 직군 -->` 표시가 원본이다.
sections_of() {
  local tpl="$1" file="$2" owner="$3" want n=0 missing=()
  while IFS= read -r want; do
    [ -n "$want" ] || continue
    n=$((n + 1))
    # 템플릿의 `<!-- 직군 -->` 표시가 남아 있어도 통과입니다.
    # 누가 그 절을 썼는지가 산출물에 보이는 편이 낫습니다
    grep -qE "^##+ +${want} *(<!--.*-->)? *\$" "$file" 2>/dev/null || missing+=("$want")
  done < <(grep -oE "^##+ +[^<]+<!-- *${owner} *-->" "$tpl" 2>/dev/null |
    sed -E 's/^##+ +//; s/ *<!--.*//')

  if [ "$n" -eq 0 ]; then
    bad "템플릿이 ${owner}에게 요구하는 절이 없습니다: $tpl"
  elif [ ${#missing[@]} -gt 0 ]; then
    bad "빠진 절: ${missing[*]}"
  else
    ok "템플릿이 요구한 ${n}개 절"
  fi
}

# 몇 줄이 걸리나. `grep -c` 는 0건이어도 `0` 을 찍고 종료 코드 1을 내므로
# `|| echo 0` 을 붙이면 `0` 이 두 줄이 되고 산술이 깨집니다. 실제로 열 자리에서 그랬습니다.
count_in() { grep -cE "$2" "$1" 2>/dev/null || true; }
count_of() { grep -cE "$1" 2>/dev/null || true; }

# 하네스를 건드렸나. 하네스는 사람이 승인해야 바뀝니다.
# hook 이 `Write`·`Edit` 을 막지만 `Bash` 로 쓰면 지나가므로 여기서 한 번 더 봅니다.
no_harness_edits() {
  local base="${1:-${WF_BASE:-dev}}" n
  # 원장 둘은 뺍니다. 리뷰 지적과 게이트 판단이 쌓이는 자리라 직군이 쓰는 것이
  # 정상이고, 하네스 규칙이 아닙니다
  n=$(git diff --name-only "$base..HEAD" 2>/dev/null |
    grep -vE '^harness/(findings-ledger\.md|gates-ledger\.tsv|metrics\.tsv)$' |
    grep -cE '^(harness/|\.claude/|\.codex/|CLAUDE\.md|AGENTS\.md)' || true)
  if [ "${n:-0}" -eq 0 ]; then
    ok "하네스 밖만 건드림"
  else
    bad "하네스를 ${n}개 건드렸습니다: $(git diff --name-only "$base..HEAD" |
      grep -vE '^harness/(findings-ledger\.md|gates-ledger\.tsv|metrics\.tsv)$' |
      grep -E '^(harness/|\.claude/|CLAUDE\.md)' | head -3 | tr '\n' ' ')…"
  fi
}

# 템플릿 자리. 직군의 checks.sh 와 run.sh 가 같은 곳을 봐야 한다
templates_dir() { printf '%s/../templates' "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; }

# 검사 넷. 한 파이프라인에서 직군마다 돌리면 47초짜리가 세 번 돕니다.
# 트리가 그대로면 결과도 그대로이므로 트리 해시로 캐시합니다.
_tree_id() {
  git write-tree 2>/dev/null || git rev-parse HEAD 2>/dev/null || printf 'unknown'
}

verify_four() {
  local cache id
  id=$(_tree_id)
  cache="${WF_WORK:-${TMPDIR:-/tmp}}/verify-$id"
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

# 백틱 안 경로가 전부 실재하나. 실재하지 않는 경로를 적었다면 코드를 안 열었다는 뜻입니다.
#
# 슬래시가 있는 것만 봅니다. `__init__.py` 처럼 이름만 적은 것은 자리를 주장하는 게
# 아니라 일반명사로 쓴 것입니다. 최소 개수 조건이 있어서 이름만 나열해 빠져나갈 수는 없습니다.
paths_exist() {
  local file="$1" repo missing=() n=0 p
  repo=$(git rev-parse --show-toplevel 2>/dev/null) || return 1
  while IFS= read -r p; do
    n=$((n + 1))
    [ -e "$repo/$p" ] || missing+=("$p")
  done < <(grep -oE '`[a-zA-Z0-9_.-]+(/[a-zA-Z0-9_.-]+)+\.(py|sh|md|toml|yml|yaml|json)`' "$file" 2>/dev/null |
    tr -d '`' | sort -u)
  # 개수는 안 봅니다. 한 줄 고치는 이슈에 경로 셋을 요구하면 안 연 파일을 적게 됩니다.
  # 본질은 **적은 것이 실재하나** 입니다
  if [ "$n" -eq 0 ]; then
    bad "백틱 안에 경로가 하나도 없습니다. 무엇을 건드릴지 적어 주세요"
  elif [ ${#missing[@]} -gt 0 ]; then
    bad "없는 경로를 적었습니다: ${missing[*]}"
  else
    ok "적힌 경로 ${n}개가 전부 실재"
  fi
}
