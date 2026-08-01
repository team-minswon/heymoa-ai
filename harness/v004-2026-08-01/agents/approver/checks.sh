#!/usr/bin/env bash
# approver는 파일을 안 냅니다. 답 한 줄이 산출물이라 러너가 직접 받습니다.
# `agent_run` 이 checks.sh 를 부르므로 자리만 지킵니다.
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/assert.sh"
ok "판정은 러너가 받습니다"
done_
