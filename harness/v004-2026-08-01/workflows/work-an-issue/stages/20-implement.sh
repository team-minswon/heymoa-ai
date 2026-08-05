#!/usr/bin/env bash
# flow:desc 구현하고 문서를 맞춘다
# flow:gate gates/plan.sh
# flow:retry 1
source "$FLOW_LIB"

# 이슈 폴더와 `plan.md` 는 게이트가 먼저 봅니다. 여기서 다시 보면 같은 조건을
# 두 곳이 갖게 되고, 실제로 한쪽이 「없으면 끝」 다른 쪽이 「없으면 실패」로 갈렸습니다
"$FLOW_AGENTS/implementer/run.sh" "$FLOW_ISSUE"
