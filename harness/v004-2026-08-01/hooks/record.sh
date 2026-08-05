#!/usr/bin/env bash
# Claude Code hook 이벤트를 워크플로 상태로 옮깁니다.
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
export FLOW_DIR="$root/.harness/runs"

# 긴 값은 잘라 넣습니다. 원본이 필요하면 transcript로 갑니다.
# `agent`는 지금 도는 직군이고 `spawn`은 이제 띄우려는 직군입니다. 섞으면
# 누가 누구를 불렀는지가 사라집니다
IFS=$'\t' read -r ev agent spawn tool arg sid aid tpath tuid < <(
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
      (.transcript_path | blank),
      (.tool_use_id | blank)
    ] | @tsv' 2>/dev/null
) || exit 0

[ -n "${ev:-}" ] || exit 0

# 한 pane이 한 실행입니다 (조사한 사례들의 공통 관용구).
#
# tmux 안에서는 `WEZTERM_PANE`을 쓰면 안 됩니다. tmux 서버가 뜰 때 값이 굳어서
# 모든 tmux pane이 같은 값을 보고, 실행이 한 파일에 섞입니다. `TMUX_PANE`이
# pane마다 다릅니다. 둘 다 없으면(cron·CI) 세션으로 가릅니다
# 물려받은 값은 덮어쓰기 전에 챙깁니다. 이게 있으면 러너 안에서 불린 세션입니다
inner="${FLOW_RUN:-}"
export FLOW_RUN="${TMUX_PANE:-${WEZTERM_PANE:-$sid}}"
FLOW_RUN="${FLOW_RUN#%}"

# 실행 하나가 폴더 하나입니다. 평평하게 쌓으면 pane마다 파일이 늘어서 곧 안 읽힙니다
FLOW_DIR="$FLOW_DIR/$FLOW_RUN"

# 직군이 뭘 했는지는 log에 시간순으로 섞여 남고(직군 이름이 줄 앞에 붙습니다),
# 여기에는 직군 하나가 한 줄로 남습니다. transcript는 원본이라 파생이 안 됩니다
_agent_row() {
  mkdir -p "$FLOW_DIR" 2>/dev/null || return 0
  printf '%s\t%s\t%s\t%s\t%s\n' \
    "$(date +%H:%M:%S)" "$1" "${2:-$agent}" "$aid" "$tpath" >>"$FLOW_DIR/agents.tsv" 2>/dev/null || true
}

# 이 세션이 무엇인가. 러너가 띄운 직군이면 그 이름, 사람과 대화하는 세션이면 `main`.
# 관측에서 둘이 안 갈리면 누가 도는지가 사라집니다
self="${HARNESS_AGENT:-main}"

# 대화하는 세션과 워크플로가 부른 직군은 규칙이 다릅니다. 양쪽 다 CLAUDE.md를 읽으므로
# 어느 쪽인지를 세션 시작에 알려 줍니다 (CLAUDE.md 규칙 6이 원본입니다)
_scope_context() {
  if [ "$self" = main ]; then
    printf '%s' "이 세션은 사람과 대화하는 세션입니다. CLAUDE.md 규칙 6이 걸립니다 — 기본값은 말만 하는 것이고, 파일을 만들거나 고치는 것은 사용자가 반영을 지시했을 때만 합니다. \"논의해보자\"·\"필요할 것 같아\"·\"만들어야 할 것 같아\"는 반영 지시가 아닙니다."
  else
    printf '%s' "이 세션은 워크플로가 부른 직군 ${self} 입니다. 파일을 고치는 것이 일이므로 CLAUDE.md 규칙 6(반영은 말할 때만)은 걸리지 않습니다. 무엇을 낼지는 당신의 AGENT.md가 정하고, 냈는지는 checks.sh가 판정합니다."
  fi
}

# shellcheck source=../lib/flow.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/flow.sh" 2>/dev/null || exit 0

# 사람이 앉은 세션에만 화면을 붙입니다. 무인 게이트가 `main`을 부를 때 그 세션도
# 여기를 지나가는데, 러너가 켜 둔 `FLOW_RUN`이 그것을 가릅니다. 안 가르면 게이트마다
# pane이 넷씩 늘어납니다
_attach_board() {
  [ "$self" = main ] || return 0
  [ -z "$inner" ] || return 0
  [ -z "${HARNESS_NO_PANES:-}" ] || return 0
  [ -n "${TMUX_PANE:-${WEZTERM_PANE:-}}" ] || return 0
  bash "$root/harness/current/bin/flow-watch" >/dev/null 2>&1 || true
}

# 한 직군이 얼마나 썼나. hook은 토큰을 안 주므로 transcript 원본을 봅니다.
# 끝난 줄에만 붙습니다 — 도는 중에는 usage가 아직 다 안 쌓였습니다
_usage() {
  [ -f "${1:-}" ] || return 0
  jq -rs '
    ([.[] | .message.usage? // empty]) as $u
    | ([.[] | .timestamp? // empty | sub("\\.[0-9]+Z$"; "Z") | fromdateiso8601] | sort) as $t
    | [ (if ($t | length) > 1 then ($t[-1] - $t[0]) else 0 end),
        ($u | map((.input_tokens // 0) + (.cache_read_input_tokens // 0)
                  + (.cache_creation_input_tokens // 0)) | add // 0),
        ($u | map(.output_tokens // 0) | add // 0)
      ] | @tsv' "$1" 2>/dev/null
}

_actor_done() {
  [ "${1:-}" = "-" ] && return 0
  local secs inb outb
  IFS=$'\t' read -r secs inb outb < <(_usage "$tpath")
  flow_actor "$1" ok "${secs:-0}" "${inb:-0}/${outb:-0}"
}

# 보드를 시작한 세션만 보드를 끝냅니다.
# 이름(`HARNESS_AGENT`)으로 가르면 `claude -p`를 직접 부른 세션이 자기를 `main`으로 보고
# 남의 보드를 닫습니다. 실제로 pane 이 통째로 사라졌습니다. 주인은 세션 id 로 박습니다
_owner_file() { printf '%s/owner' "$FLOW_DIR"; }
_own_board() { mkdir -p "$FLOW_DIR" 2>/dev/null && printf '%s' "$sid" >"$(_owner_file)"; }
_owns_board() { [ "$(cat "$(_owner_file)" 2>/dev/null)" = "$sid" ]; }

# `claude -p`로 띄운 자식 세션도 `HARNESS_AGENT`가 비어서 이름이 `main`이 됩니다.
# 그대로 두면 대화 세션의 액터 줄을 덮어씁니다. 보드 주인이 아니면 갈라 부릅니다
if [ "$self" = main ] && [ -f "$(_owner_file)" ] && ! _owns_board; then
  self="자식 claude"
fi

case "$ev" in
  SessionStart)
    # 보드는 먼저 뜬 대화 세션이 갖습니다. 뒤에 붙는 세션이 flow_init 을 부르면
    # 상태 파일이 비워져서 그때까지의 액터와 라벨이 통째로 날아갑니다
    if [ "$self" = main ] && [ -z "$inner" ] && [ ! -f "$(_owner_file)" ]; then
      flow_init "$FLOW_RUN" --label "${self} · ${root##*/}"
      _own_board
      _attach_board
    fi
    flow_actor "$self" running
    # 러너가 띄운 직군은 `SubagentStart`가 안 옵니다. 자기 세션으로 뜨기 때문입니다.
    # 그래서 이 transcript가 누구 것인지를 아는 자리가 여기뿐입니다
    [ -z "${HARNESS_AGENT:-}" ] || _agent_row session "$HARNESS_AGENT"
    jq -nc --arg c "$(_scope_context)" \
      '{hookSpecificOutput:{hookEventName:"SessionStart", additionalContext:$c}}'
    ;;
  SubagentStart)
    flow_actor "$agent" running
    flow_log "▶ $agent 시작"
    _agent_row start
    ;;
  SubagentStop)
    _actor_done "$agent"
    flow_log "◀ $agent 끝"
    _agent_row stop
    ;;
  PreToolUse)
    # 누가 불렀는지가 핵심입니다. 직군 안이면 그 직군, 아니면 이 세션 자신
    [ "$agent" = "-" ] && who="$self" || who="$agent"
    if [ "$spawn" != "-" ]; then
      what="⇢ $spawn${arg:+ — }${arg#-}"
    elif [ "$arg" = "-" ]; then
      what="$tool"
    else
      what="$tool $arg"
    fi
    flow_log "$who $what"
    # 로그에 남는 것은 시작뿐입니다. 끝날 때까지 화면에 세워 둡니다
    [ "$tuid" = "-" ] || flow_tool "$sid.$tuid" "$who" "$what"
    ;;
  # 실패한 호출은 `PostToolUse`가 아니라 `PostToolUseFailure`로 옵니다.
  # 앞엣것만 받으면 실패한 줄이 턴이 끝날 때까지 도는 것처럼 서 있습니다
  PostToolUse | PostToolUseFailure)
    [ "$tuid" = "-" ] || flow_tool_clear "$sid.$tuid"
    ;;
  Stop)
    # 거부되거나 중단된 호출은 끝 이벤트가 안 옵니다. 턴 경계에서 쓸어냅니다
    flow_tool_reset "$sid"
    flow_log "$self 턴 끝"
    ;;
  SessionEnd)
    _actor_done "$self"
    # 직군 하나가 끝난 것과 판이 끝난 것은 다릅니다
    _owns_board || exit 0
    flow_done ok
    rm -f "$(_owner_file)" 2>/dev/null
    # 화면도 같이 거둡니다. 안 거두면 죽은 상태 파일을 가리키는 pane 이 남습니다
    bash "$root/harness/current/lib/pane.sh" close-all >/dev/null 2>&1
    ;;
esac

exit 0
