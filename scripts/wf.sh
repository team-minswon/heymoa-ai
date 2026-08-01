#!/usr/bin/env bash
# 워크플로를 이름으로 돌립니다.
#
#   scripts/wf.sh                   돌릴 수 있는 것 목록
#   scripts/wf.sh checks            돌린다
#   scripts/wf.sh work APP-327      이슈를 넘긴다
#   scripts/wf.sh work APP-327 --mode unattended
#
# 경로를 외우지 않아도 되게 하려는 것입니다. 보드의 WORKFLOWS 목록이 이 이름을 씁니다.

set -uo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

_dirs() { find "$root"/harness/v*/workflows -maxdepth 1 -mindepth 1 -type d 2>/dev/null | sort; }
_about() { head -n1 "$1/about" 2>/dev/null; }
_stages() { find "$1/stages" -maxdepth 1 -type f -perm -u+x 2>/dev/null | wc -l | tr -d ' '; }

if [ $# -eq 0 ]; then
  printf '%-14s %-8s %s\n' 이름 단계 설명
  while IFS= read -r d; do
    [ -d "$d/stages" ] || continue
    printf '%-14s %-8s %s\n' "${d##*/}" "$(_stages "$d")단계" "$(_about "$d")"
  done < <(_dirs)
  exit 0
fi

name=$1; shift
dir=""
while IFS= read -r d; do
  [ "${d##*/}" = "$name" ] && { dir=$d; break; }
done < <(_dirs)
[ -n "$dir" ] || { echo "그런 워크플로가 없습니다: $name" >&2; exit 1; }

# 이슈 키가 첫 인자로 오면 단계들이 볼 수 있게 넘깁니다
case "${1:-}" in
  APP-*) export WF_ISSUE=$1; shift ;;
esac

# 상태는 레포 안에 둡니다. TMPDIR 에 두면 노트북을 껐을 때 지난 실행이 사라집니다
export WF_DIR="${WF_DIR:-$root/.harness/runs/$name}"

lib=$(dirname "$dir")/../lib
exec bash "$lib/wf-run.sh" "$dir" --name "$name" "$@"
