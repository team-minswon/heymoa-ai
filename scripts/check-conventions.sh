#!/bin/sh
# 브랜치명·커밋 제목이 조직 표준(docs pm/github/README.md)에 맞는지 검사합니다.
# 부르는 것은 로컬 git hook 하나뿐입니다. CI는 Actions 과금 때문에 `5d45f4b`에서 지웠고,
# 그래서 이 검사는 `--no-verify` 한 번으로 우회됩니다. 강제가 아니라 실수 방지입니다.
# 정규식은 여기 한 곳에만 삽니다.
set -eu

TITLE_RE='^(build|chore|ci|docs|feat|fix|perf|refactor|revert|style|test)(\([a-z0-9-]+\))?: .+'
# `harness`는 Linear 키 자리의 예외입니다. 하네스 구성은 이슈로 만들지 않습니다.
BRANCH_RE='^(build|chore|ci|docs|feat|fix|perf|refactor|revert|style|test)/(app-[0-9]+|harness)/[a-z0-9-]+$'

check_title() {
    # $1: 검사할 제목. 통과 0, 위반 1(+stderr).
    # git이 만드는 제목(merge·fixup·squash)은 형식을 못 지키므로 통과시킵니다.
    # 이 예외는 여기 한 곳에만 둡니다 — message와 commits가 다르게 판정하면
    # 로컬 hook을 통과한 커밋이 CI에서 막힙니다.
    case "$1" in
        "Merge "* | "fixup!"* | "squash!"*) return 0 ;;
    esac
    if printf '%s' "$1" | grep -qE "$TITLE_RE"; then
        return 0
    fi
    echo "커밋 제목이 형식에 맞지 않습니다: $1" >&2
    return 1
}

case "${1:-}" in
    branch)
        name=${2:-}
        if printf '%s' "$name" | grep -qE "$BRANCH_RE"; then
            exit 0
        fi
        echo "브랜치명이 규칙에 맞지 않습니다: $name" >&2
        echo "형식은 <type>/app-<번호>/<영문-slug>입니다. 예) feat/app-69/fastapi-scaffold" >&2
        echo "app- 접두가 없으면 Linear가 PR을 잡지 못합니다." >&2
        exit 1
        ;;
    commits)
        # git log를 먼저 돌려 실패를 잡습니다. heredoc 안에서 치환하면 fatal이 나도
        # 빈 입력을 순회한 뒤 exit 0이 되어 규약 게이트가 통째로 우회됩니다.
        if ! subjects=$(git log --no-merges --format='%s' "${2:-}" 2>&1); then
            echo "커밋 범위를 읽지 못했습니다: ${2:-}" >&2
            echo "$subjects" >&2
            exit 1
        fi
        # heredoc으로 while을 현재 셸에서 돌립니다 — CI의 `< <(...)`(bash 전용)를 POSIX로 옮긴 것입니다.
        # 파이프였다면 서브셸이라 fail·exit이 새어나가지 않습니다.
        fail=0
        while IFS= read -r subject; do
            [ -z "$subject" ] && continue
            check_title "$subject" || fail=1
        done <<EOF
$subjects
EOF
        exit "$fail"
        ;;
    message)
        subject=$(sed -n '1p' "${2:?메시지 파일 경로가 필요합니다}")
        check_title "$subject" || {
            echo "형식은 <type>(scope 선택): 제목입니다. 예) feat: fastapi 스캐폴드" >&2
            exit 1
        }
        exit 0
        ;;
    *)
        echo "usage: check-conventions.sh {branch <이름>|commits <rev-range>|message <파일>}" >&2
        exit 2
        ;;
esac
