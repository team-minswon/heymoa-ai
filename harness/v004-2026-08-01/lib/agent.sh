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

# 지금 커밋 안 된 자리가 어디인가. 경로만 셉니다 — 내용까지 넣으면 커밋을 제대로
# 한 회차도 dirty 에서 clean 으로 바뀐 것이 차이로 잡힙니다.
#
# 러너가 자기 것으로 쓰는 자리는 뺍니다. `.busy` 는 `bin/flow` 가, 게이트 원장은
# 판정자가 씁니다. 직군이 만든 것이 아닌데 직군의 실패로 잡혔습니다
_agent_dirty() {
  git -C "$1" status --porcelain --untracked-files=all -- \
    . ':(exclude).busy' ':(exclude)harness/gates-ledger.tsv' 2>/dev/null |
    sed 's/^...//' | sort
}

# 워크플로가 부른 것이면 진행을 그쪽 로그로 흘립니다. 직접 부르면 `flow_log` 가 없고,
# 그때는 화면도 없으므로 조용히 지나갑니다
# shellcheck source=flow.sh
[ -f "${FLOW_LIB:-}" ] && source "$FLOW_LIB" 2>/dev/null

# 직군이 말하는 것을 한 줄씩 로그로 흘립니다. 안 흘리면 끝날 때까지 화면이 비어서
# 무엇을 하는 중인지도, 막혔는지도 밖에서 알 수가 없습니다
_agent_stream() {
  command -v flow_log >/dev/null 2>&1 || { cat >/dev/null; return 0; }
  local line text
  while IFS= read -r line; do
    text=$(printf '%s' "$line" | jq -r '
      select(.type == "assistant") | .message.content[]?
      | select(.type == "text") | .text | gsub("\\s+"; " ") | .[0:100]' 2>/dev/null)
    [ -n "$text" ] && flow_log "$1 · $text"
  done
  return 0
}

# 모델과 추론 강도는 직군이 정합니다. AGENT.md frontmatter의 `model`·`effort`를
# 그대로 넘깁니다 — 읽기만 하는 직군에 옵스를 태울 이유가 없습니다.
_agent_front() {
  awk -v k="$2" -F': *' '
    /^---$/ { n++; if (n == 2) exit; next }
    n == 1 && $1 == k { print $2; exit }' "$1" 2>/dev/null
}

# 사람이 없는 구간에서 **레포를 고치는** 직군은 격리 안에서만 돕니다.
# 자기 작업 자리에만 쓰는 직군(`writes: work`)은 메인에서 돌아도 되돌릴 것이 없습니다.
# 선언이 없으면 레포를 고치는 것으로 봅니다. 조심하는 쪽이 기본입니다.
_agent_require_sandbox() {
  local repo=$1 dir=$2
  [ "$(_agent_front "$dir/AGENT.md" writes)" = work ] && return 0
  [ "$(git -C "$repo" rev-parse --git-common-dir)" != "$(git -C "$repo" rev-parse --git-dir)" ] && return 0
  echo "무인 구간은 워크트리 안에서만 돕니다. 지금은 메인입니다: $repo" >&2
  return 1
}

# 프롬프트는 **안 변하는 것부터** 씁니다. 캐시는 접두사가 같아야 살아서,
# `git diff` 를 앞에 두면 커밋 한 번에 뒤따르는 spec·plan 전문이 통째로 다시 실립니다.
# 회차를 거듭할수록 그 값이 큽니다.
_agent_prompt() {
  local name=$1 issue=$2 mode=$3 task=$4 last=$5 work=$6
  printf '%s\n' "Linear 이슈 ${issue}를 맡습니다. 당신은 $name 입니다."
  printf '%s\n' "무엇을 내야 하는지는 당신의 AGENT.md에 있습니다."
  # 자기 자리를 절대 경로로 알려 줍니다. AGENT.md 의 `$FLOW_WORK` 는 셸 변수라
  # 그대로 읽으면 상대 경로에 씁니다. 워크트리에서 돌면 엉뚱한 곳에 남습니다
  printf '%s\n' "당신의 작업 폴더는 ${work} 입니다. AGENT.md 가 \$FLOW_WORK/${name}/ 라고 적은 자리가 여기입니다."

  local d
  d=$(find "$PWD/docs/issues" -maxdepth 1 -type d -name "${issue}-*" 2>/dev/null | head -1)

  # **맡은 이슈가 무엇인지를 싣습니다.** 안 주면 직군이 이슈 키만 보고 판단합니다.
  # APP-320 이 그렇게 완주했고, 이슈와 무관한 설계가 게이트를 만점으로 통과했습니다
  if [ -f "${FLOW_WORK:-}/issue.md" ]; then
    printf '\n---\n%s\n' "맡은 이슈의 본문입니다. 무엇을 하는 이슈인지는 여기가 원본입니다."
    cat "$FLOW_WORK/issue.md"
  fi

  # 리뷰가 돌려보낸 것이면 무엇을 지적받았는지를 싣습니다. 안 주면 같은 것을
  # 다시 냅니다
  if [ -f "${FLOW_WORK:-}/review.md" ] && [ "$name" != approver ]; then
    printf '\n---\n%s\n' "지난 회차 리뷰 지적입니다. 여기 적힌 것을 고치는 것이 이번 일입니다."
    cat "$FLOW_WORK/review.md"
  fi

  # **앞 단계가 이미 읽은 것을 실어 보냅니다.** 안 주면 같은 레포를 처음부터
  # 다시 읽습니다. 실제로 설계 24분의 대부분이 같은 파일을 다시 읽는 시간이었습니다.
  if [ -n "$d" ]; then
    local prior
    for prior in spec.md plan.md; do
      [ -f "$d/$prior" ] || continue
      printf '\n---\n%s\n' "이미 나와 있는 것입니다. 다시 조사하지 마세요. 여기 없는 것만 확인하세요."
      printf '# %s\n' "${d#"$PWD"/}/$prior"
      cat "$d/$prior"
    done
  fi

  # 여기부터가 회차마다 달라지는 것입니다.
  if [ "$mode" = unattended ]; then
    printf '\n%s\n' "사람이 보지 않습니다. 경로는 실제로 열어보고 적고, 판정 명령을 댈 수 있는 문장만 쓰세요."
  fi
  # 게이트 판정자는 물음과 선택지를 받습니다
  [ -n "${FLOW_GATE_QUESTION:-}" ] && {
    printf '\n%s\n' "물음: ${FLOW_GATE_QUESTION}"
    [ -n "${FLOW_GATE_OPTIONS:-}" ] && printf '%s\n' "선택지: ${FLOW_GATE_OPTIONS//|/, }"
    printf '%s\n' "고른 것을 ${work}/answer.txt 에 한 줄로 쓰세요. 설명도 제목도 붙이지 마세요."
  }

  # **무엇이 바뀌었는지 보여 줍니다.** 도구를 줘도 어디를 볼지 모르면
  # 레포를 처음부터 훑습니다. 변경 위치는 git 이 이미 알고 있습니다
  local base="${FLOW_BASE:-dev}"
  if git rev-parse --verify -q "$base" >/dev/null 2>&1; then
    local stat
    stat=$(git diff --stat "$base..HEAD" 2>/dev/null | tail -40)
    if [ -n "$stat" ]; then
      printf '\n---\n%s\n' "이 브랜치가 ${base} 대비 바꾼 것입니다. 자세한 것은 \`git diff ${base}..HEAD -- <경로>\` 로 보세요."
      printf '%s\n' "$stat"
    fi
    local dirty
    dirty=$(git status --porcelain 2>/dev/null | head -20)
    [ -n "$dirty" ] && printf '\n%s\n%s\n' "아직 커밋 안 한 것:" "$dirty"
  fi

  # 지난 판정을 그대로 돌려줍니다. 안 주면 같은 것을 다시 내고 같은 이유로 또 거절됩니다
  if [ -n "$last" ] && [ -f "$last" ]; then
    printf '\n---\n%s\n' "지난번에 낸 것이 아래 이유로 거절됐습니다. 그 자리부터 고치세요."
    cat "$last"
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
  mode="${FLOW_MODE:-attended}"
  [ "$mode" = unattended ] && { _agent_require_sandbox "$repo" "$dir" || return 1; }

  work="${FLOW_WORK:-$repo/.harness/runs/adhoc}/$name"
  mkdir -p "$work" || return 1

  # 이 직군이 무엇을 남겼는지 끝나고 대조할 기준입니다. 들어올 때 이미 더러웠던
  # 자리는 이 직군 몫이 아닙니다
  local before; before=$(_agent_dirty "$repo")

  # 앞 회차의 판정이 남아 있으면 그것을 프롬프트에 실어 보냅니다
  local last=""
  [ -s "$work/checks.txt" ] && grep -q '거절' "$work/checks.txt" && last="$work/checks.txt"
  _agent_prompt "$name" "$issue" "$mode" "$task" "$last" "$work" >"$work/prompt.md"

  local model effort opts=()
  model=$(_agent_front "$dir/AGENT.md" model)
  effort=$(_agent_front "$dir/AGENT.md" effort)
  [ -n "$model" ] && opts+=(--model "$model")
  [ -n "$effort" ] && opts+=(--effort "$effort")

  # 이 세션이 대화가 아니라 직군이라는 것을 hook에 알립니다. 안 넘기면 관측에
  # `main`으로 잡혀서 누가 도는지가 사라집니다
  # 세션 id 를 미리 정해 남깁니다. 끝난 뒤 `claude --resume $(cat <자리>/session)` 으로
  # 그 대화를 이어받아 왜 그렇게 판단했는지 물을 수 있습니다
  # `acceptEdits` 는 파일 편집만 통과시키고 Bash 는 승인을 기다립니다. 무인에는
  # 답할 사람이 없어서 직군이 `git commit` 앞에서 멈추고, 아래 커밋 검사가 그것을
  # 실패로 잡습니다. **사람이 없는 판에서만** 엽니다 — 그 판은 `_agent_require_sandbox`
  # 가 워크트리 안이라고 확인한 뒤에만 여기 옵니다
  local perm=acceptEdits
  [ "$mode" = unattended ] && perm=bypassPermissions

  local t0 t1 sid
  sid=$(uuidgen | tr 'A-Z' 'a-z')
  printf '%s\n' "$sid" >"$work/session"
  t0=$(date +%s)
  # **프롬프트는 stdin 으로 넘깁니다.** 인자로 주면 길이 한계에 걸립니다 — 지난 회차
  # 리뷰를 실어 보내는 회차에서 실제로 넘쳤고, 직군이 뜨지도 못하고 죽었습니다
  HARNESS_AGENT="$name" \
    HARNESS_READONLY="$([ "$(_agent_front "$dir/AGENT.md" writes)" = work ] && echo 1)" \
    claude -p --session-id "$sid" --output-format stream-json --verbose \
    --agent "$name" --permission-mode "$perm" "${opts[@]}" \
    <"$work/prompt.md" 2>"$work/stderr.log" |
    tee "$work/stream.jsonl" |
    _agent_stream "$name"
  local rc=${PIPESTATUS[0]}
  t1=$(date +%s)

  # 사람이 읽는 보고는 마지막 result 하나입니다. 원본은 stream.jsonl 에 남습니다
  jq -r 'select(.type == "result") | .result // empty' \
    "$work/stream.jsonl" >"$work/report.md" 2>/dev/null
  [ -s "$work/report.md" ] || tail -5 "$work/stderr.log" >"$work/report.md" 2>/dev/null
  if [ $rc -ne 0 ]; then
    printf 'fail\t%s\t%s\t%s\tclaude 종료 코드 %s\n' \
      "$mode" "$((t1 - t0))" "${model:-기본}" "$rc" >"$work/status"
    return 1
  fi

  # 판정은 있으면 겁니다. 절 이름과 분량을 세는 판정은 일한 것을 거절하기만 했고,
  # 무엇이 됐는지는 검사 넷과 codex 리뷰가 봅니다
  rc=0
  if [ -x "$dir/checks.sh" ]; then
    "$dir/checks.sh" "$issue" >"$work/checks.txt" 2>&1
    rc=$?
    cat "$work/checks.txt"
  fi

  # **레포를 고치는 직군은 커밋까지가 일입니다.** 안 하면 다음 직군이 그 위에 얹고,
  # 워크트리를 거둘 때 같이 사라집니다. 자기 보고가 아니라 트리를 봅니다 —
  # 들어올 때 없던 자리가 커밋 안 된 채로 남아 있으면 안 담긴 것입니다
  if [ "$rc" -eq 0 ] && [ "$(_agent_front "$dir/AGENT.md" writes)" != work ]; then
    local left
    left=$(comm -13 <(printf '%s\n' "$before") <(_agent_dirty "$repo") | tr '\n' ' ')
    if [ -n "${left// /}" ]; then
      printf '  ✗ 고친 것을 커밋하지 않았습니다: %s\n' "$left" | tee -a "$work/checks.txt"
      rc=1
    fi
  fi
  printf '%s\t%s\t%s\t%s\n' \
    "$([ $rc -eq 0 ] && echo ok || echo fail)" "$mode" "$((t1 - t0))" "${model:-기본}" >"$work/status"
  return $rc
}


# 직군 여럿을 동시에 돌립니다. 서로 안 기대는 것만 여기 넣으세요.
#
#   agent_par <이슈키> <직군> <직군>…
#
# 러너에 DAG를 넣지 않는 이유: 실제로 병렬인 자리가 몇 곳뿐인데
# 스케줄러를 만들면 그 몇 곳보다 스케줄러가 큽니다.
agent_par() {
  local issue=$1; shift
  local dir names=("$@") pids=() rc=0 i=0
  dir="$(cd "$(dirname "${BASH_SOURCE[1]}")" && pwd)"

  for n in "${names[@]}"; do
    "$FLOW_AGENTS/$n/run.sh" "$issue" &
    pids+=($!)
  done
  for p in "${pids[@]}"; do
    wait "$p" || rc=1
    i=$((i + 1))
  done
  return $rc
}