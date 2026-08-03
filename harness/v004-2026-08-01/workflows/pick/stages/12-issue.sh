#!/usr/bin/env bash
# wf:desc 이슈 본문을 받는다
#
# 본문 없이 도는 파이프라인은 엉뚱한 것을 설계하고도 완주합니다. APP-320이
# 그랬습니다 — 「Linear 이슈 생성 거절」 대신 「본문이 안 들어온다」를 설계했고
# 게이트가 만점으로 통과시켰습니다. 그래서 여기서 못 받으면 멈춥니다.
source "$WF_LIB"
out="$WF_WORK/issue.md"
err="$WF_WORK/issue.err"

if ! uv run python -m scripts.harness_loop.linear show "$WF_ISSUE" >"$out" 2>"$err"; then
  rm -f "$out"
  wf_log "이슈 본문을 못 받았습니다. LINEAR_API_KEY 를 확인하세요"
  tail -3 "$err" >&2   # 파이썬 예외는 마지막 줄이 원인입니다
  exit 1
fi

[ -s "$out" ] || { rm -f "$out"; wf_log "이슈 본문이 비었습니다"; exit 1; }
wf_log "본문을 받았습니다 — $(head -1 "$out")"
