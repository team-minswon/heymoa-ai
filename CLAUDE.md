# heymoa-agent

heymoa의 AI 서비스다. 설계 스펙에서는 **heymoa-ai**라 부른다. 이름만 다르고 같은 것이다.
FastAPI + LangGraph, **내부 전용**. 브라우저는 절대 여기 직접 닿지 않는다 (auth·CORS 없음).

책임은 셋이다:

1. 회의 분석. SQS 큐에서 요청 ID를 받아 본문을 heymoa-server `GET /internal/v1/meeting-analyses/{requestId}`로 되묻고, 지정 영역을 heymoa-server로 callback(RUNNING 누적 → TERMINAL). APP-604의 새 배정은 요청 A SUMMARY, 화자 분리 뒤 요청 B RELATIONS·ITEM_ENRICHMENT다. server 선배포 전환 동안 옛 영역 조합도 계속 받는다
2. 노트 삭제 뒤 재연결. 회의 분석과 같은 큐에서 `NOTE_DELETION_RECONNECTION_REQUESTED`를 받아 `GET /internal/v1/note-deletion-reconnections/{requestId}`로 본문을 되묻고 callback한다. 프로젝트 분석(개념 요약) 큐는 APP-827이 걷어냈다
3. `POST /internal/v1/agent-chats/{chatId}/messages`. 202로 끊고 LangGraph 루프의 프레임을 Valkey Stream `heymoa:turn:{turnId}` 에 쓴다. 쓰기 도구 승인은 `…/approvals/{approvalId}/resolve`가 같은 스트림에 이어 쓴다

## 규칙 6개

1. **의존은 안쪽으로만.** LangGraph도 FastAPI도 infrastructure이고 port(Protocol) 뒤에 숨는다.
   무엇을 import하면 안 되는지는 `pyproject.toml`의 import-linter 계약이 갖는다. `uv run lint-imports`로 확인한다
2. **API 공통 스펙의 정본은 `../docs`의 `origin/main`이다.** 여기로 복사하지 않는다.
   **워킹 트리를 그냥 읽지 마라.** 그 리포는 남의 작업 브랜치에 체크아웃돼 있을 수 있다.
   실제로 그것 때문에 낡은 스키마로 설계를 한 번 썼다.
   **`origin/main` ref 자체도 낡는다. 읽기 전에 fetch한다.** 안 하면 병합된 계약 변경이
   안 보여서, 우리 코드가 계약을 어긴 것처럼 보인다. 실제로 그렇게 진단해서 없는 문제를
   남의 리포에 이슈로 팔 뻔했다
   ```bash
   git -C ../docs fetch origin -q
   git -C ../docs show origin/main:contracts/specs/openapi3-ai.yml
   ```
3. **`toolCredentials`는 LangGraph `context=`(runtime context)로만 흐른다.** state는 물론
   **`configurable`에 문자열로 넣어도 checkpoint metadata에 영속화된다.**
   `get_checkpoint_metadata`가 스칼라를 전부 복사하기 때문이다. 로그에는 마스킹된 형태만 남는다
4. **main에서 직접 구현하지 않는다.** 이슈 1개 = worktree 1개 = 브랜치 1개 = PR 1개.
   **이슈 계층이 곧 브랜치 계층이다.** 자식 이슈의 PR은 `dev`가 아니라 부모 이슈의
   브랜치로 올리고, 부모는 자식이 다 들어온 뒤 `dev`로 한 번 간다. 흡수된 자식 이슈는
   병합 뒤 삭제하고 이름을 squash 본문에 남긴다 (`landing-a-pr` skill)
5. **문체는 표면으로 가릅니다.** 사람에게 말을 거는 표면(이슈·PR 본문·커밋 메시지·리뷰·대화·
   코드 주석·docstring·사용자에게 보이는 문자열)은 **존댓말**입니다.
   `docs/`의 설명 산문(spec·plan·ADR·design·llmops·archive)은 **평어가 기본이고, 문체를
   리뷰에서 지적하지 않습니다** — 기존 문서가 섞여 있어 통일 재작성은 하지 않습니다.
   영어를 직역한 말투를 쓰지 않습니다
6. **반영은 말할 때만 한다.** — **사람과 대화하는 세션에만 걸리는 규칙이다.**
   `Agent` 도구로 부른 직군은 파일을 고치는 것이 일이므로 여기 걸리지 않는다.
   그쪽은 자기 `AGENT.md`가 무엇을 낼지 정하고 검사 넷과 피어 리뷰가 판정한다.

   대화의 기본값은 **말만 하는 것**이다. 조사·읽기·설계안 제시까지가 기본이고,
   파일을 만들거나 고치는 것은 **사용자가 반영을 지시했을 때만** 한다.

   | | 말 |
   |---|---|
   | 반영 지시다 | **"반영해줘"** · "적용해" · "구현해" · "만들어줘" · "고쳐줘" |
   | 반영 지시가 아니다 | "논의해보자" · "어떻게 하지" · "필요할 것 같아" · "해보고 싶어" · "만들어야 할 것 같아" · "정하고 싶어" |

   애매하면 안 한다. 안 해서 드는 비용은 한 번 더 묻는 것이고, 해서 드는 비용은
   **사용자가 이해하지 못한 코드가 쌓이는 것**이다. 후자가 이 레포가 고치려는 문제
   자체다 — 하네스가 무인으로 만든 구조를 사용자가 납득하지 못해 APP-298이 통째로
   되돌렸다. 브레인스토밍 중에 파일을 고치면 대화 중에도 같은 문제가 반복된다

## 명령어

```bash
uv sync                    # 의존성

# 검사 넷. PR 전에 전부 통과해야 한다
uv run ruff check . && uv run ruff format --check . && uv run mypy \
  && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest

uv run pytest -m "not eval and not integration and not e2e and not benchmark"   # 단위만. not eval을 반드시 적는다

# heymoa-server와 컨테이너로 함께 띄워 lane을 끝까지 굴린다. 그쪽 이미지가 필요하다
uv run pytest -m "pair and not eval"

# benchmarks/ 연구 도구의 단위 테스트. 기본 실행·짝 검사에 안 끼고 exp 브랜치와 2단계 관문에서 돈다
uv run pytest -m "benchmark and not eval"
```

**`pytest`에 `-m`을 직접 주면 `addopts`의 `not eval and not pair and not benchmark`가 풀려서
과금되는 eval이 같이 돈다.** 마커를 줄 때는 `not eval`을 항상 같이 적는다.

**`pair`는 `heymoa-app:local` 이미지가 있어야 실행된다.** 이미지가 없으면 검사를
건너뛰지 않고 실패해야 한다. 짝 검사를 실행하지 않은 상태를 통과로 처리하면 안 된다.
계약 vocabulary, 도구 경로, 자격 증명 실패는 짝 검사에서만 드러났다.

## 작업 방식

**설계는 이 레포에 없다.** 무엇을 왜 구현하고 어떤 순서로 진행할지는 `heymoa-harness`
플러그인의 `/moa:*`가 정한다. `/moa:issue`로 어디까지 왔는지 보고, `/moa:spec`으로
설계를 정하고, `/moa:plan`이 `docs/issues/APP-<번호>-<slug>/plan.md`를 쓴다.

**`plan.md`가 서면 `/implement APP-<번호>`를 돌린다.** `implementing-an-issue` skill이
implementer → tester → 검사 넷 → PR 순서를 갖는다. 단계마다 직군 하나다.

피어 리뷰는 작성 주체의 반대 CLI가 맡는다 — Claude 작성은 Codex, Codex 작성은 Claude다.
실행·도구 제한은 `harness/current/skills/code-review/peer-review.md`를 따른다.
**매 PR마다 도는 게이트가 아니다.** 언제 부르고 언제 멈추는지는
`code-review` skill의 리뷰 프로토콜 하나가 갖는다. 내리는 절차는 `landing-a-pr`에 있다.

**하네스 수정은 Linear 이슈 없이 바로 한다.** 반영하려면 사람이 `harness/`를 수정한 PR의 diff를
확인해야 한다. 러너를 걷어내는 급의 구조 개편이면 `harness/v00N-<날짜>/`를 새로
판다. 왜 v005가 이 모양인지는
[ADR](docs/decisions/2026-08-19-harness-v005-implementation-only.md)에 있다.

**실험을 돌리는 것도 Linear 이슈를 안 판다.** 실험은 코드를 안 바꾸고 무엇이 나왔는지만
남기므로, 이슈를 파면 결론 하나에 이슈 하나가 쌓인다. 브랜치는 `exp/<실험-이름>`이고
커밋되는 것은 `definition.yaml`과 `manifest.json`, 발행한 보고서 폴더 `docs/reports/<lane>/<시각>-<실험>/`뿐이다(기록 본문은 gitignore).
dev 에는 보고서 폴더만 별도 squash 로 들어간다.
**실험 워크트리는 `datasets/store/`가 비어 있으므로 돌리기 전에 데이터셋을 이관한다**
(명령과 확인법은 `docs/design/experiments.md`). 안 하면 샘플로 물러서 다른 표본을 잰다. 이슈를
파는 자리는 **실험 코드나 채점을 고칠 때**다 — 그건 제품 코드와 같은 규칙을 받는다.

항상 적용할 규칙만 남긴다.

- **주석은 그 코드가 사는 계층의 말로만 쓴다.** 타입 체커·린터·라이브러리 내부 사정을
  코드 옆에 옮겨 적지 않는다. mypy가 왜 못 좁히는지, 어느 오버로드가 안 맞는지는
  코드를 읽는 사람에게 필요한 정보가 아니다. 주석에는 **이 코드가 무엇을 하려는지**를
  한 줄로 적는다. 설계 근거는 `docs/`로, 경위는 git으로 보낸다.
  라이브러리 문서를 인용하지 않는다. 설명이 코드보다 길면 주석이 아니라 문서다
- 이슈는 Linear(label `heymoa-ai`), PR은 GitHub. **status `Todo`인 것만 착수한다.** `Backlog`는 아직 막힌 것이다
- **식별자(브랜치명·파일명)는 영어만.** 문서 본문·이슈 제목·커밋 메시지는 한글
- **제목(PR·squash·커밋)은 명사형으로 끝낸다.** 서술어는 본문에. Linear가 PR 제목을 이슈에
  붙여서 서술어 제목은 목록에서 튄다. `feat: … checkpointer 추가`(O), `… 붙입니다`(X).
  `landing-a-pr` skill의 "명사형 제목"에 표가 있다
- 기본 브랜치는 **`dev`**다. 부모가 없는 이슈의 feature는 dev로 PR을 올리고(자식이 있으면
  규칙 4), dev에서 main으로는 배포할 때 올린다(heymoa-server와 같다)
- **Linear 키는 브랜치와 PR에 필수, 커밋에는 선택이다.** 조직 표준(docs `pm/github/README.md`)이
  세 리포에 그렇게 정했다. PR 제목은 `[APP-69] 제목`, 브랜치는 `<type>/app-69/<영문-slug>`,
  본문은 `Closes APP-69`로 닫는다. 커밋 제목에 키를 넣어도 CI가 막지 않는다
- **LangGraph·LangChain API는 기억으로 답하지 않는다.** context7으로 문서를 당겨서 확인한다.
  API가 자주 바뀌어서 기억은 대체로 틀리다

## 문서

- **compact가 기본.** 결정과 근거 한 줄이면 충분하다. 설명이 코드보다 길면 설명을 지운다.
  같은 사실을 두 문서에 적지 않는다. 링크한다
- **결정을 남길 땐 `docs/decisions/`에 ADR 한 장.** frontmatter에 `scope`(harness|service)와
  `status`(active|superseded|reverted). **되돌리는 조건**을 반드시 적는다.
  그게 없으면 잠정 결정이 영구 규칙처럼 굳는다. **ADR을 더하면 `docs/README.md`의 결정 표에도
  한 줄을 더한다.** 표의 `scope`·`status`가 frontmatter와 같아야 한다

**문서 색인은 [`docs/README.md`](docs/README.md)다.** 필요한 내용을 주제별로 찾을 수 있다.
문서를 추가하거나 삭제하면 색인도 함께 수정한다. **v005에서 문서와 색인을 대조하던
검사를 삭제했으므로, 색인 갱신을 빠뜨려도 검사에 걸리지 않는다.** 이 파일에 같은 목록을 중복해서 적지 않는다.

`docs/` 밖에 있는 둘만 적는다.

| 무엇을 알고 싶은가 | 어디 |
|---|---|
| 우리가 구현할 API·SSE 이벤트 | [`../docs/contracts/`](../docs/contracts/README.md) |
| 하네스 현재 버전 | [`harness/current/`](harness/current/README.md) |
| PRD·spec·이슈를 어디서 쓰나 | [`heymoa-harness`](https://github.com/team-minswon/heymoa-harness) 플러그인의 `/moa:*` |

우리가 소유하지 않는 것: public edge, 유저 인증, 비즈니스 데이터 원본(note·user·workspace),
OAuth refresh token, 회의 분석 잡의 상태·재시도·워치독. 전부 heymoa-server 소유다.

**예외 하나가 PRO-33 실시간 lane이다.** 확정 전사를 언제 얼마나 묶어 분석할지는
heymoa-ai가 정하고, 그 **소비 커서(워터마크)·재시도·회수도 heymoa-ai가 갖는다**
([APP-466](https://linear.app/minswon/issue/APP-466)). 배치 정책의 지배 변수가
AI 호출 왕복 시간이라 그것을 관측하는 쪽이 가져야 하고, server 리스너에서 돌면
전사 세션 락을 쥔 채 실행되어 오디오 경로와 다투기 때문이다. **전사 원본과 후보 정본은
그대로 heymoa-server 소유이고 `heymoa` DB에 쓰지 않는다.**
