#!/usr/bin/env bash
# wf:desc 이슈 폴더와 spec 자리
# wf:on_ok end
source "$WF_LIB"
branch=$(git rev-parse --abbrev-ref HEAD)
slug=${branch##*/}
d="docs/issues/${WF_ISSUE}-${slug}"
mkdir -p "$d" || exit 1
[ -f "$d/spec.md" ] || cp "$WF_AGENTS/../templates/spec.md" "$d/spec.md"
wf_log "$d 를 만들었습니다"
