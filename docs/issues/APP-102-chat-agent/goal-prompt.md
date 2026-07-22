# CLI 무인 실행용 goal 프롬프트

## 인계 시점 상태 (2026-07-23)

**구현은 한 줄도 시작 안 했습니다.** 준비만 끝났습니다.

| 무엇 | 상태 |
|---|---|
| 상위 설계 `spec.md` | `dev`에 있습니다 (`108d551`) |
| 임베딩 결정 ADR | `docs/decisions/2026-07-23-embedding-in-mvp.md` |
| 계약 변경 | PR [docs#2](https://github.com/team-minswon/docs/pull/2) **열려 있습니다. 아직 병합 전입니다** |
| 하네스 규칙 4개 | `visualize` · `writing-issues` · `issue-tracking` · `autonomous-run` |
| Linear | APP-128 Done / **APP-76 · 78 · 108 · 79 전부 Todo** |
| 브랜치·worktree | 없습니다. `dev`가 `origin/dev`와 같습니다 |

### 다음 사람이 알아야 할 것

- **계약 PR이 아직 안 병합됐습니다.** `chatKind`가 `origin/main`에 없어서
  `tests/unit/test_contract_parity.py`가 그걸 못 봅니다. APP-76을 시작하기 전에
  PR을 병합하거나, 병합 전이라는 걸 알고 진행하십시오
- **권한을 열어야 무인 실행이 됩니다.** `claude --dangerously-skip-permissions`가
  아니면 첫 승인에서 멈춥니다. 자기 권한 확대는 분류기가 막아서 제가 못 열었습니다
- `OPENAI_API_KEY`가 `.env`에 있어야 마지막 단계(챗봇 실제 응답 확인)까지 갑니다

---

아래 블록을 `/goal`에 그대로 넣으시면 됩니다.

---

```
heymoa-agent의 챗봇 agent를 끝까지 구현합니다. 이슈를 하나씩 순서대로, 이슈마다 설계부터 병합까지 완주하십시오.

## 이슈 순서 (의존 순)

APP-76 (채팅 루프) → APP-78 (전사 임베딩) → APP-108 (도구 레지스트리 + 검색 도구) → APP-79 (승인 흐름 + 외부 도구)

APP-108의 transcripts.search가 APP-78의 임베딩을 쓰므로 순서를 지키십시오. 넷 다 Todo이고 assignee는 이민형입니다. 앞 이슈가 Done이 되기 전에 다음 이슈를 시작하지 마십시오.

docs/issues/APP-102-chat-agent/spec.md는 넷을 아우르는 상위 설계입니다. 이걸 읽고 시작하되, 그대로 베끼지 마십시오 — 이슈마다 자기 설계를 새로 해야 합니다.

## Step 0 — 시작 전 한 번만

docs/issues/APP-102-chat-agent/spec.md와 docs/decisions/2026-07-23-embedding-in-mvp.md가 평어로 쓰여 있습니다. CLAUDE.md 규칙 5가 "전부 존댓말"로 바뀌었으니 두 문서를 존댓말로 고치고 커밋하십시오. 내용은 바꾸지 마시고 말투만 고치십시오.

## 이슈 하나마다 밟을 순서

working-an-issue skill을 열고 따르되, 아래를 반드시 지키십시오.

1. 이슈 본문을 읽고 코드와 대조합니다. 이미 구현된 항목이 있으면 이슈를 먼저 고쳐 쓰십시오
2. dev를 origin/dev로 맞춘 뒤 worktree를 만들고 feat/app-<번호>/<영문-slug> 브랜치를 팝니다. 이슈 1개 = worktree 1개 = 브랜치 1개 = PR 1개입니다
3. 브랜치를 판 그 순간 Linear 이슈를 In Progress로 바꾸고 착수 댓글(①)을 답니다
4. superpowers:brainstorming으로 그 이슈의 설계를 새로 합니다. 상위 spec은 방향이지 답이 아닙니다 — 이 이슈에서 갈리는 지점을 직접 찾아 정하고 docs/issues/APP-<번호>-<slug>/spec.md에 쓰십시오. 무인 구간이므로 승인을 기다리지 말고 판단해서 진행하되 무엇을 정했는지 남기십시오
5. spec을 커밋하고 설계 확정 댓글(②)을 답니다
6. superpowers:writing-plans로 같은 폴더에 plan.md를 씁니다
7. superpowers:subagent-driven-development로 구현합니다. 리뷰어에게 .superpowers/sdd/task-N-review.md에 판정 전문을 쓰게 지시하십시오
8. TDD입니다. 테스트를 먼저 쓰고 실패를 확인한 뒤 구현하십시오
9. 구현하다 spec과 다르게 가게 되면 그 자리에서 댓글(③)을 답니다. 막히거나 우회하면 댓글(④)입니다
10. 검사 넷을 두 번 돌립니다: uv run ruff check . / uv run mypy / uv run lint-imports --cache-dir .cache/import-linter / uv run pytest
11. PR을 올립니다. 본문에 Closes APP-<번호>를 넣고, 무엇을 바꿨는지·무엇을 일부러 안 했는지·특히 봐줬으면 하는 곳을 적으십시오
12. @codex review로 리뷰를 요청합니다. 지적이 오면 그 스레드에 무엇을 왜 고쳤는지 답글을 답니다. 5분이 지나도 응답이 없고 CI가 통과했으면 병합합니다
13. squash merge 직후 이슈를 Done으로 바꾸고 완료 댓글(⑤)을 답니다. 된 것·안 된 것·설계와 달라진 것 셋을 적으십시오
14. 다음 이슈로 넘어갑니다

## 이슈 상태와 댓글

harness/v001-2026-07-22/rules/issue-tracking.md를 따르십시오. 요약하면 이렇습니다.

상태는 브랜치를 팔 때 In Progress, PR이 병합된 직후 Done입니다. PR을 올린 시점이 아니라 병합된 시점입니다.

댓글은 다섯 순간에만 답니다. ① 착수 ② 설계 확정 ③ 설계와 다르게 갔을 때 ④ 막히거나 우회했을 때 ⑤ 완료. ③과 ④는 발견한 그 자리에서 다십시오 — 몰아서 쓰면 이유를 잊습니다. 도배하지도 침묵하지도 마십시오.

## 지킬 것

- 한국어는 전부 존댓말입니다. 문서·이슈·댓글·커밋·PR·리뷰 답글·코드 주석 전부입니다
- 문서·이슈·PR·댓글에 mermaid로 시각화하십시오. rules/visualize.md와 rules/writing-issues.md를 따르십시오. 이슈에 설계를 복붙하지 마시고 spec을 링크하십시오
- LangGraph·LangChain API는 기억으로 답하지 마시고 context7으로 문서를 당기거나 uv run python으로 실제 시그니처를 찍어 확인하십시오
- ../docs를 읽을 때는 git -C ../docs show origin/main:<경로>를 쓰십시오. 워킹 트리는 남의 브랜치입니다
- 설계에 "이런 함정이 있다"를 적기 전에 명령 한 줄로 실재하는지 확인하십시오

## 승인을 기다리지 마십시오

harness/v001-2026-07-22/rules/autonomous-run.md를 따르십시오. superpowers의 승인 게이트에서 멈추지 마시고 판단해서 통과시키되, 통과시킨 게이트를 그 이슈 폴더의 decisions.md에 표로 남기십시오. 무엇을 사용자 대신 정했고 왜 그랬고 되돌리려면 무엇을 해야 하는지 적으십시오.

막히면 멈추지 마시고 우회하십시오. heymoa-server가 아직 준비 안 된 경로(APP-105 In Progress, APP-107 Todo)는 E2E를 포기하고 통합 테스트까지만 만든 뒤 그 사실을 이슈 댓글(④)과 완료 댓글(⑤)에 남기십시오. 계약을 고쳐야 하면 ../docs에 worktree를 만들어 PR을 올리십시오 — 추가·optional로만 바꿔 하위 호환을 지키십시오.

## 끝나면

챗봇이 실제로 답하는 것을 확인하십시오. 서버 없이도 우리 엔드포인트에 직접 요청을 넣어 SSE 스트림이 흐르는지 보고, 그 실제 응답을 리포트에 넣으십시오.

그다음 docs/issues/APP-102-chat-agent/report.md에 한 장짜리 리포트를 쓰고 Artifact로 발행하십시오. 담을 것은 넷입니다: 무엇이 끝났나(PR 링크·이슈 상태), 사용자 대신 내린 결정, 무엇이 안 됐고 왜, 다음에 사용자가 해야 할 것. mermaid로 그리십시오 — 줄글 리포트는 아침에 안 읽힙니다.

APP-76·78·108·79가 전부 Done이고 리포트가 나오면 끝입니다.
```
