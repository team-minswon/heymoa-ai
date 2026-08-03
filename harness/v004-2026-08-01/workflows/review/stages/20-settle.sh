#!/usr/bin/env bash
# wf:desc 남은 지적을 가른다
# wf:gate gates/clean.sh
# wf:on_ok end
source "$WF_LIB"
wf_log "리뷰가 끝났습니다. 내리는 절차는 landing-a-pr 에 있습니다"
