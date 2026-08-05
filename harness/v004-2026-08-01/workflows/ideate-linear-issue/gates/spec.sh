#!/usr/bin/env bash
# 대화가 끝났으면 무엇이 남았나.
#
# 대화는 스크립트가 대신 못 합니다. 그래서 판정만 합니다 —
# **이슈가 생겼나, spec 이 남았나.** 둘 다 없으면 그 대화는 사라집니다.
#
# 실제로 하루치 브레인스토밍이 Linear 댓글에만 남고 spec 이 없었습니다.
# 다음 사람은 무엇을 왜 그렇게 정했는지 못 봅니다.
source "$WF_LIB"

case "$WF_ANSWER" in
  "") ;;
  없음) wf_log "이슈 없이 끝냈습니다"; wf_goto end; exit 0 ;;
  APP-*)
    printf '%s' "$WF_ANSWER" > "$WF_WORK/issue-key"
    d=$(ls "$PWD"/docs/ideation/"$WF_ANSWER"-*.md 2>/dev/null | head -1)
    [ -n "$d" ] || { wf_log "docs/ideation/$WF_ANSWER-<slug>.md 가 없습니다. 정한 것을 거기 남기세요"; exit 1; }
    exit 0 ;;
  *) wf_log "이슈 키나 '없음' 을 답하세요"; exit 1 ;;
esac

wf_gate "정한 것을 이슈와 이력으로 남기셨나요? 이슈 키를 답하세요 (docs/ideation/<키>-<slug>.md 가 있어야 합니다)" \
  "없음"
