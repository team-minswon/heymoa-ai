#!/usr/bin/env bash
# 이슈 하나에 무엇이 얼마나 들었는지 셉니다.
#
#   scripts/wf-metrics.sh            이슈별
#   scripts/wf-metrics.sh --agents   이슈 × 직군별
#   scripts/wf-metrics.sh --write    harness/metrics.tsv 에 둘 다 씁니다
#
# 원천은 Claude Code transcript입니다. hook은 토큰을 안 주고 transcript에만 있습니다.
#
#   <프로젝트>/<세션>.jsonl                 본 세션
#   <프로젝트>/<세션>/subagents/agent-*.jsonl  직군 하나가 파일 하나 (`attributionAgent`)
#
# 이슈는 `gitBranch`의 `app-<번호>`로 가릅니다.
#
# 무엇을 답하려는 셈인가: **설계를 두껍게 하면 구현이 싸지는가.**
# 리뷰 횟수와 토큰을 같이 봅니다. 하나만 보면 한쪽으로 옮긴 것을 아낀 것으로 착각합니다.

set -uo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
out="$root/harness/metrics.tsv"
projects="$HOME/.claude/projects"

command -v jq >/dev/null || { echo "jq가 필요합니다." >&2; exit 1; }

# 파일 하나 → `이슈 직군 리뷰 초 입력 출력 캐시읽기 캐시생성` 한 줄
scan_one() {
  jq -rs '
    ( [ .[] | .gitBranch? // empty | capture("app-(?<n>[0-9]+)"; "i").n ] | first ) as $issue
    | ( [ .[] | .attributionAgent? // empty ] | first // "·" ) as $agent
    | [ .[] | .message.usage? // empty ] as $u
    | ( [ .[] | .timestamp? // empty | sub("\\.[0-9]+Z$"; "Z") | fromdateiso8601 ] | sort ) as $t
    | ( [ .[] | select(.type=="assistant") | .message.content? // [] | .[]?
              | select(.type=="tool_use" and .name=="Bash") | .input.command? // empty ]
        | map(select(test("(^|[;&|] *)codex +review"))) | length ) as $rv
    | if $issue == null then empty else
        [ $issue, $agent, $rv,
          (if ($t | length) > 1 then ($t[-1] - $t[0]) else 0 end),
          ($u | map(.input_tokens // 0)                 | add // 0),
          ($u | map(.output_tokens // 0)                | add // 0),
          ($u | map(.cache_read_input_tokens // 0)      | add // 0),
          ($u | map(.cache_creation_input_tokens // 0)  | add // 0)
        ] | @tsv
      end' "$1" 2>/dev/null
}

rows=$(
  for d in "$projects"/*heymoa-agent*; do
    [ -d "$d" ] || continue
    while IFS= read -r f; do
      r=$(scan_one "$f")
      [ -n "$r" ] && printf '%s\n' "$r"
    done < <(find "$d" -name '*.jsonl' 2>/dev/null)
  done
)
[ -n "$rows" ] || { echo "transcript를 찾지 못했습니다: $projects" >&2; exit 1; }

by_issue() {
  printf '%s\n' "$rows" | awk -F'\t' '
    { s[$1]++; rv[$1]+=$3; d[$1]+=$4; i[$1]+=$5; o[$1]+=$6; cr[$1]+=$7; cc[$1]+=$8 }
    END { for (k in s) printf "APP-%s\t%d\t%d\t%d\t%d\t%d\t%d\t%d\n",
            k, s[k], rv[k], d[k], i[k], o[k], cr[k], cc[k] }
  ' | sort -t- -k2 -n
}

by_agent() {
  printf '%s\n' "$rows" | awk -F'\t' '
    { k=$1 SUBSEP $2; s[k]++; rv[k]+=$3; d[k]+=$4; i[k]+=$5; o[k]+=$6; cr[k]+=$7; cc[k]+=$8 }
    END { for (k in s) { split(k, p, SUBSEP)
            printf "APP-%s\t%s\t%d\t%d\t%d\t%d\t%d\t%d\t%d\n",
              p[1], p[2], s[k], rv[k], d[k], i[k], o[k], cr[k], cc[k] } }
  ' | sort -t- -k2 -n
}

# 초는 파일별 첫 줄과 마지막 줄의 차이를 더한 것입니다. 동시에 돈 세션이 있으면
# 벽시계보다 커집니다 — 사람이 기다린 시간이 아니라 들어간 시간입니다
H_ISSUE=$'이슈\t파일\t리뷰\t초\t입력\t출력\t캐시읽기\t캐시생성'
H_AGENT=$'이슈\t직군\t파일\t리뷰\t초\t입력\t출력\t캐시읽기\t캐시생성'

case "${1:-}" in
  --write)
    { printf '# 이슈별\n%s\n%s\n\n# 이슈 × 직군별\n%s\n%s\n' \
        "$H_ISSUE" "$(by_issue)" "$H_AGENT" "$(by_agent)"; } >"$out"
    echo "$out 에 썼습니다."
    ;;
  --agents) printf '%s\n%s\n' "$H_AGENT" "$(by_agent)" | column -t -s$'\t' ;;
  *)        printf '%s\n%s\n' "$H_ISSUE" "$(by_issue)" | column -t -s$'\t' ;;
esac
