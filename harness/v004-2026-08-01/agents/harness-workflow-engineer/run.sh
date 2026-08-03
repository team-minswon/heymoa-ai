#!/usr/bin/env bash
# harness-workflow-engineer 하나를 돌립니다. 절차는 lib/agent.sh 한 곳에 있습니다.
set -uo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../lib" && pwd)/agent.sh"
agent_run harness-workflow-engineer "$@"
