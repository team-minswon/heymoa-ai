#!/usr/bin/env bash
# wf:desc 테스트
# wf:on_ok end
# wf:on_fail 90-report
source "$WF_LIB"
# addopts의 `not eval`을 풀지 않습니다 — 마커를 직접 주면 과금되는 eval이 같이 돕니다
uv run pytest
