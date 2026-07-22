# CLI 무인 실행용 goal 프롬프트

아래 블록을 `/goal`에 그대로 넣으시면 됩니다.

---

```
heymoa-agent의 챗봇 agent를 끝까지 구현합니다. 설계는 docs/issues/APP-102-chat-agent/spec.md에 이미 있으니 새로 브레인스토밍하지 마시고, 이슈를 하나씩 순서대로 완주하십시오.

## 이슈 순서 (의존 순)

APP-76 (채팅 루프) → APP-78 (전사 임베딩) → APP-108 (도구 레지스트리 + 검색 도구) → APP-79 (승인 흐름 + 외부 도구)

APP-108의 transcripts.search가 APP-78의 임베딩을 쓰므로 순서를 지키십시오. 넷 다 Todo이고 assignee는 이민형입니다.

## Step 0 — 시작 전 한 번만

docs/issues/APP-102-chat-agent/spec.md와 docs/decisions/2026-07-23-embedding-in-mvp.md가 평어로 쓰여 있습니다. CLAUDE.md 규칙 5가 "전부 존댓말"로 바뀌었으니 두 문서를 존댓말로 고치고 커밋하십시오. 내용은 바꾸지 마시고 말투만 고치십시오.

## 이슈 하나마다 밟을 순서

working-an-issue skill을 열고 그대로 따르되, 아래를 반드시 지키십시오.

1. Linear 이슈를 In Progress로 바꾸고 assignee가 이민형인지 확인합니다
2. dev를 origin/dev로 맞춘 뒤 worktree를 만들고 feat/app-<번호>/<영문-slug> 브랜치를 팝니다. 이슈 1개 = worktree 1개 = 브랜치 1개 = PR 1개입니다
3. 설계가 spec.md에 이미 있으므로 brainstorming을 건너뛰고 superpowers:writing-plans로 docs/issues/APP-<번호>-<slug>/plan.md를 씁니다
4. superpowers:subagent-driven-development로 구현합니다. 리뷰어에게 .superpowers/sdd/task-N-review.md에 판정 전문을 쓰게 지시하십시오
5. TDD입니다. 테스트를 먼저 쓰고 실패를 확인한 뒤 구현하십시오
6. 검사 넷을 두 번 돌립니다: uv run ruff check . / uv run mypy / uv run lint-imports --cache-dir .cache/import-linter / uv run pytest. 두 번째 실행에서 깨지는 것이 실제로 있습니다
7. PR을 올립니다. 본문에 Closes APP-<번호>를 넣고, 무엇을 바꿨는지·무엇을 일부러 안 했는지·특히 봐줬으면 하는 곳을 적으십시오
8. @codex review로 리뷰를 요청합니다. 지적이 오면 그 스레드에 무엇을 왜 고쳤는지 답글을 답니다. 5분이 지나도 응답이 없고 CI가 통과했으면 병합합니다
9. squash merge 후 Linear 이슈를 Done으로 바꿉니다
10. 다음 이슈로 넘어갑니다

## 지킬 것

- 한국어는 전부 존댓말입니다. 문서·이슈·커밋·PR·리뷰 답글·코드 주석 전부입니다
- 문서·이슈·PR에 mermaid로 시각화하십시오. harness/v001-2026-07-22/rules/visualize.md와 writing-issues.md를 따르십시오. 이슈에 설계를 복붙하지 마시고 spec을 링크하십시오
- LangGraph·LangChain API는 기억으로 답하지 마시고 context7으로 문서를 당겨 확인하십시오
- ../docs를 읽을 때는 git -C ../docs show origin/main:<경로>를 쓰십시오. 워킹 트리는 남의 브랜치입니다
- 설계에 "이런 함정이 있다"를 적기 전에 명령 한 줄로 실재하는지 확인하십시오

## 승인을 기다리지 마십시오

harness/v001-2026-07-22/rules/autonomous-run.md를 따르십시오. superpowers의 승인 게이트에서 멈추지 마시고 판단해서 통과시키되, 통과시킨 게이트를 docs/issues/APP-102-chat-agent/decisions.md에 표로 남기십시오. 무엇을 사용자 대신 정했고 왜 그랬고 되돌리려면 무엇을 해야 하는지 적으십시오.

막히면 멈추지 마시고 우회하십시오. heymoa-server가 아직 준비 안 된 경로(APP-105 In Progress, APP-107 Todo)는 E2E를 포기하고 통합 테스트까지만 만든 뒤 그 사실을 기록하십시오. 계약을 고쳐야 하면 ../docs에 worktree를 만들어 PR을 올리십시오 — 추가·optional로만 바꿔 하위 호환을 지키십시오.

## 끝나면

챗봇이 실제로 답하는 것을 확인하십시오. 서버 없이도 우리 엔드포인트에 직접 요청을 넣어 SSE 스트림이 흐르는지 보고, 그 실제 응답을 리포트에 넣으십시오.

그다음 docs/issues/APP-102-chat-agent/report.md에 한 장짜리 리포트를 쓰고 Artifact로 발행하십시오. 담을 것은 넷입니다: 무엇이 끝났나(PR 링크·이슈 상태), 사용자 대신 내린 결정, 무엇이 안 됐고 왜, 다음에 사용자가 해야 할 것. mermaid로 그리십시오 — 줄글 리포트는 아침에 안 읽힙니다.

APP-76·78·108·79가 전부 Done이고 리포트가 나오면 끝입니다.
```
