#!/bin/sh
# rules의 위반 신호 중 기계 판정이 되는 것을 diff에서 미리 겁니다.
# 리뷰(codex) 앞에서 돌리는 사전 필터라 오탐이 있어도 됩니다 — 판정은 리뷰가 합니다.
# 그래서 종료 코드는 항상 0이고, 발견은 stdout 한 줄씩입니다: [rule장] 파일:행: 내용
#
# 사용: rules-lint.sh [<diff-range>]   기본 range는 origin/dev...HEAD
set -eu

range=${1:-origin/dev...HEAD}
found=0

report() { # $1 rule장  $2 파일:행  $3 내용
    printf '[%s] %s: %s\n' "$1" "$2" "$3"
    found=$((found + 1))
}

# 추가된 줄만 파일:행과 함께 뽑습니다. 형식: 파일<TAB>행<TAB>내용
added_lines() {
    git diff -U0 "$range" -- "$@" | awk '
        /^\+\+\+ b\// { file = substr($0, 7); next }
        /^@@/ { split($3, a, ","); line = substr(a[1], 2) - 1; next }
        /^\+/ && !/^\+\+\+/ { line++; printf "%s\t%d\t%s\n", file, line, substr($0, 2) }
    '
}

# di: 환경 변수 직접 읽기는 infrastructure/config/ 밖이면 위반 신호
added_lines '*.py' | grep -E 'os\.(environ|getenv)' | grep -v 'infrastructure/config/' \
    | while IFS="$(printf '\t')" read -r f l c; do report di "$f:$l" "config 밖 환경 변수 읽기: $c"; done || true

# di: 테스트의 monkeypatch는 주입 실패 단서
added_lines 'tests/*.py' | grep -F 'monkeypatch' \
    | while IFS="$(printf '\t')" read -r f l c; do report di "$f:$l" "monkeypatch — 주입이면 필요 없는 일: $c"; done || true

# testing: -m 마커에 not eval 누락 (문서·스크립트·CI 포함)
added_lines | grep -E -- '-m +"[^"]*"|-m +'"'"'[^'"'"']*'"'"'' | grep -F -- '-m' | grep -Fv 'not eval' | grep -E 'pytest' \
    | while IFS="$(printf '\t')" read -r f l c; do report testing "$f:$l" "-m 에 not eval 누락: $c"; done || true

# testing: pair 테스트에 skip 추가
added_lines 'tests/*.py' | grep -E 'skip' | grep -iE 'pair' \
    | while IFS="$(printf '\t')" read -r f l c; do report testing "$f:$l" "pair 는 skip 금지 — 실패해야 합니다: $c"; done || true

# ai-slop: 리뷰어에게 말 거는 주석
added_lines '*.py' '*.md' | grep -E '#.*(기존 로직|수정됨|변경했습니다|이렇게 바꿨|리팩터링 ?(했|됨))' \
    | while IFS="$(printf '\t')" read -r f l c; do report ai-slop "$f:$l" "리뷰어용 주석: $c"; done || true

# ai-slop: 주석 처리된 코드
added_lines '*.py' | grep -E '^[^	]*	[0-9]+	[[:space:]]*# *(def |class |await |return |import )' \
    | while IFS="$(printf '\t')" read -r f l c; do report ai-slop "$f:$l" "주석 처리된 코드: $c"; done || true

# persistence: for 블록 안의 repository await (N+1 근사).
# diff가 아니라 바뀐 파일 전체를 봅니다 — for와 await가 다른 hunk에 갈리면 diff만으로 못 봅니다.
for file in $(git diff --name-only "$range" -- 'src/*.py'); do
    [ -f "$file" ] || continue
    awk -v f="$file" '
        match($0, /^[[:space:]]*(async )?for .*:/) { fi = length($0) - length(ltrim($0)); infor = 1; next }
        function ltrim(s) { sub(/^[[:space:]]+/, "", s); return s }
        infor {
            ind = length($0) - length(ltrim($0))
            if (ltrim($0) != "" && ind <= fi) { infor = 0 }
            else if (/await .*(repository|repo|_dao|session)\./) {
                printf "[persistence] %s:%d: for 안의 DB await (N+1 의심): %s\n", f, NR, ltrim($0)
            }
        }
    ' "$file"
done | sort -u | while read -r line; do echo "$line"; found=$((found + 1)); done || true

echo "rules-lint: 검사 완료 (range: $range). 발견은 위 줄들이고, 판정은 리뷰가 합니다."
exit 0
