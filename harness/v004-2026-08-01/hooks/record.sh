#!/usr/bin/env bash
# Claude Code hook 이벤트를 wf 상태로 옮깁니다.
#
# 어떤 직군이 떴고 그 안에서 어떤 도구를 썼는지가 여기에서만 남습니다.
# SDK 스트림은 subagent 안을 못 보지만 hook은 그 안에서도 발화합니다
# (`agent_type`·`agent_id` 필드가 그래서 있습니다).
#
# 어떤 이벤트가 와도 exit 0입니다. 기록이 세션을 막으면 안 됩니다.
set -uo pipefail

payload=$(cat) || exit 0
command -v jq >/dev/null 2>&1 || exit 0

root="${CLAUDE_PROJECT_DIR:-$PWD}"

# 상태는 레포 안에 둡니다. TMPDIR에 두면 노트북을 껐을 때 사라져서,
# 다음 실행이 지난 실행을 못 봅니다 (v003이 그랬습니다).
export WF_DIR="$root/.harness/runs"

# 긴 값은 잘라 넣습니다. 원본이 필요하면 transcript로 갑니다.
# `agent`는 지금 도는 직군이고 `spawn`은 이제 띄우려는 직군입니다. 섞으면
# 누가 누구를 불렀는지가 사라집니다
IFS=$'\t' read -r ev agent spawn tool arg sid aid tpath < <(
  printf '%s' "$payload" | jq -r '
    def cut($n): if type == "string" then .[0:$n] else . end;
    def blank: if . == null or . == "" then "-" else . end;
    [ (.hook_event_name // "-"),
      (.agent_type | blank),
      (.tool_input.subagent_type | blank),
      (.tool_name | blank),
      ((.tool_input.file_path // .tool_input.command // .tool_input.pattern
        // .tool_input.description // .tool_input.skill // null)
        | if type == "string" then
            (gsub("[[:space:]]+"; " ")
             | sub("^cd [^;&]+(; *|&& *)"; "")   # 앞의 cd는 매번 같아서 자리만 먹습니다
             | cut(64))
          else . end | blank),
      ((.session_id // "unknown") | cut(8)),
      (.agent_id | blank),
      (.transcript_path | blank)
    ] | @tsv' 2>/dev/null
) || exit 0

[ -n "${ev:-}" ] || exit 0

# 한 pane이 한 실행입니다 (조사한 사례들의 공통 관용구).
#
# tmux 안에서는 `WEZTERM_PANE`을 쓰면 안 됩니다. tmux 서버가 뜰 때 값이 굳어서
# 모든 tmux pane이 같은 값을 보고, 실행이 한 파일에 섞입니다. `TMUX_PANE`이
# pane마다 다릅니다. 둘 다 없으면(cron·CI) 세션으로 가릅니다
export WF_RUN="${TMUX_PANE:-${WEZTERM_PANE:-$sid}}"
WF_RUN="${WF_RUN#%}"

# 실행 하나가 폴더 하나입니다. 평평하게 쌓으면 pane마다 파일이 늘어서 곧 안 읽힙니다
WF_DIR="$WF_DIR/$WF_RUN"

# 직군이 뭘 했는지는 log에 시간순으로 섞여 남고(직군 이름이 줄 앞에 붙습니다),
# 여기에는 직군 하나가 한 줄로 남습니다. transcript는 원본이라 파생이 안 됩니다
_agent_row() {
  mkdir -p "$WF_DIR" 2>/dev/null || return 0
  printf '%s\t%s\t%s\t%s\t%s\n' \
    "$(date +%H:%M:%S)" "$1" "$agent" "$aid" "$tpath" >>"$WF_DIR/agents.tsv" 2>/dev/null || true
}

# shellcheck source=../lib/wf.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/wf.sh" 2>/dev/null || exit 0

case "$ev" in
  SessionStart)
    wf_init "$WF_RUN" --label "claude · ${root##*/}"
    ;;
  SubagentStart)
    wf_actor "$agent" running
    wf_log "▶ $agent 시작"
    _agent_row start
    ;;
  SubagentStop)
    wf_actor "$agent" ok
    wf_log "◀ $agent 끝"
    _agent_row stop
    ;;
  PreToolUse)
    # 누가 불렀는지가 핵심입니다. 최상위 세션이면 `·`, 직군 안이면 그 직군 이름
    [ "$agent" = "-" ] && who="·" || who="$agent"
    if [ "$spawn" != "-" ]; then
      wf_log "$who ⇢ $spawn${arg:+ — }${arg#-}"
    elif [ "$arg" = "-" ]; then
      wf_log "$who $tool"
    else
      wf_log "$who $tool $arg"
    fi
    ;;
  Stop)
    wf_log "· 턴 끝"
    ;;
  SessionEnd)
    wf_done ok
    ;;
esac

exit 0
