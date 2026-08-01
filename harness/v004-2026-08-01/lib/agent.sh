#!/usr/bin/env bash
# 직군 하나를 돌리는 공통 절차. 직군의 `run.sh`가 source 해서 `agent_run`을 부릅니다.
#
#   agent_run <직군> <이슈키> [작업 설명 파일]
#
#   0   냈고 계약을 지켰습니다
#   1   못 냈거나 계약을 어겼습니다
#
# 직군마다 다른 것은 `AGENT.md`(무엇을 하나)와 `checks.sh`(무엇을 냈다고 할 수 있나)
# 둘뿐입니다. 부르고 판정하는 절차는 여기 한 곳에 있습니다.

_agent_repo() { git rev-parse --show-toplevel 2>/dev/null; }

# 사람이 없는 구간은 격리 안에서만 돕니다. 메인 워크트리에서 무인으로 돌면
# 되돌릴 수 없는 것을 되돌릴 수 없이 만듭니다.
_agent_require_sandbox() {
  local repo=$1
  [ "$(git -C "$repo" rev-parse --git-common-dir)" != "$(git -C "$repo" rev-parse --git-dir)" ] && return 0
  echo "무인 구간은 워크트리 안에서만 돕니다. 지금은 메인입니다: $repo" >&2
  return 1
}

_agent_prompt() {
  local name=$1 issue=$2 mode=$3 task=$4
  printf '%s\n' "Linear 이슈 $issue를 맡습니다. 당신은 $name 입니다."
  printf '%s\n' "무엇을 내야 하는지와 형식은 당신의 AGENT.md에 있습니다. 절 이름을 바꾸지 마세요."
  printf '%s\n' "낸 뒤에 checks.sh가 형식을 판정합니다. 통과하지 못하면 되돌아옵니다."
  if [ "$mode" = unattended ]; then
    printf '%s\n' "사람이 보지 않습니다. 경로는 실제로 열어보고 적고, 판정 명령을 댈 수 있는 문장만 쓰세요."
  fi
  [ -n "$task" ] && [ -f "$task" ] && { printf '\n---\n'; cat "$task"; }
  return 0
}

agent_run() {
  local name=$1 issue=${2:-} task=${3:-}
  local dir repo mode work
  dir="$(cd "$(dirname "${BASH_SOURCE[1]}")" && pwd)"
  [ -n "$issue" ] || { echo "사용법: run.sh <이슈키> [작업 설명 파일]" >&2; return 1; }

  repo=$(_agent_repo) || { echo "git 저장소가 아닙니다." >&2; return 1; }
  mode="${WF_MODE:-attended}"
  [ "$mode" = unattended ] && { _agent_require_sandbox "$repo" || return 1; }

  work="${WF_WORK:-$repo/.harness/runs/adhoc}/$name"
  mkdir -p "$work" || return 1

  _agent_prompt "$name" "$issue" "$mode" "$task" >"$work/prompt.md"
  claude -p --agent "$name" --permission-mode acceptEdits "$(cat "$work/prompt.md")" \
    >"$work/report.md" 2>&1
  local rc=$?
  if [ $rc -ne 0 ]; then
    printf 'fail\t%s\tclaude 종료 코드 %s\n' "$mode" "$rc" >"$work/status"
    return 1
  fi

  "$dir/checks.sh" "$issue" >"$work/checks.txt" 2>&1
  rc=$?
  cat "$work/checks.txt"
  printf '%s\t%s\n' "$([ $rc -eq 0 ] && echo ok || echo fail)" "$mode" >"$work/status"
  return $rc
}
