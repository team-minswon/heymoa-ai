#!/usr/bin/env bash
# wf:desc 검사 넷
# wf:on_ok end
source "$WF_LIB"
# 트리 해시로 캐시합니다. 같은 트리를 `wf checks`로 또 돌려도 다시 안 돕니다
source "$(dirname "$WF_LIB")/assert.sh"
verify_four
