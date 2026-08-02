#!/usr/bin/env bash
# wf:desc 지금 어떻게 생겼나
# wf:retry 1
source "$WF_LIB"
"$WF_AGENTS/surveyor/run.sh" "$WF_ISSUE" || exit 1

# 작은 이슈는 여기서 끝냅니다. 한 줄 고치는 데 설계 24분을 쓰면
# 하네스가 비용입니다. 크기는 triager 가 pick 에서 판정해 둡니다
size=$(grep -m1 -oE '작음|보통|큼' "$WF_WORK/../pick.work/triager/report.md" 2>/dev/null)
if [ "$size" = 작음 ]; then
  wf_log "작은 이슈입니다. 공격과 설계를 건너뜁니다"
  wf_goto 40-settle
fi
