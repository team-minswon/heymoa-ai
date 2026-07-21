# heymoa-agent

heymoa의 AI 서비스. 형제 리포의 설계 스펙에서는 **heymoa-ai**라 부른다 — 이름만 다르고 같은 것이다.
FastAPI + LangGraph, **내부 전용**. 브라우저는 절대 여기 직접 닿지 않는다 (auth·CORS 없음).

책임은 둘뿐이다:

1. `POST /internal/v1/analyses` — 전사 전체를 받아 202 반환 후 비동기 분석 → heymoa-server로 callback
2. `POST /internal/v1/agent-chats/{chatId}/messages` — LangGraph 루프를 SSE로 스트리밍

## 불변 규칙 4개

1. **의존은 안쪽으로만.** `domain/`·`application/`은 `fastapi`·`langgraph`·`sqlalchemy`·`httpx`를 import하지 않는다. LangGraph는 infrastructure이고 port 뒤에 숨는다. import-linter가 CI에서 잡는다
2. **계약이 진실의 원본.** `contracts/`는 미러다 — 고치지 마라. 스키마를 바꿔야 하면 `../docs/contracts/`에서 바꾸고 다시 당겨온다
3. **`toolCredentials`는 LangGraph `context=`(runtime context)로만 흐른다.** state는 물론 **`configurable`에 문자열로 넣어도 checkpoint metadata에 영속화된다** — `get_checkpoint_metadata`가 스칼라를 전부 복사한다([재현](docs/superpowers/specs/2026-07-21-langgraph-llmops-standard.md#1--시크릿은-context로만--계약-문서가-틀렸다)). 로그로 나갈 땐 마스킹된 형태로만 존재한다
4. **main에서 직접 구현하지 않는다.** 이슈 1개 = worktree 1개 = 브랜치 1개 = PR 1개

## 레이어

```
src/heymoa_ai/
├── domain/          # 순수 파이썬, 외부 의존 0. entities + ports(Protocol)
├── application/     # use_cases: RunAnalysis, StreamAgentChat  ← 계약 엔드포인트 2개와 1:1
├── infrastructure/  # LangGraph 그래프, LLM, Postgres checkpointer, Linear/GitHub
└── presentation/    # FastAPI 라우터 + 계약 pydantic 스키마 + DI
```

`domain/`에서 시작해 바깥으로 갈수록 프레임워크가 늘어난다. 반대 방향 import는 없다.

## 명령어

```bash
uv sync                    # 의존성
uv run ruff check .        # 린트   (uv run ruff format . 로 포맷)
uv run mypy                # 타입   (strict)
uv run lint-imports        # 레이어 의존 방향
uv run pytest              # 전체   (uv run pytest tests/unit 으로 유닛만)
```

## 작업 방식

- 이슈는 Linear(label `heymoa-ai`), PR은 GitHub. **status `Todo`인 것만 착수한다** — `Backlog`는 아직 막힌 것
- **식별자(브랜치명·파일명)는 영어만.** 문서 본문·이슈 제목·커밋 메시지는 한글
- 기본 브랜치는 **`dev`** — feature → dev PR, dev → main은 배포 시점 (heymoa-server와 동일)
- 브랜치명 `<type>/app-<번호>/<영문 slug>` (예 `feat/app-69/fastapi-scaffold`) —
  **`app-` 접두 필수**. Linear는 `app-69` 전체 식별자를 찾지 `69`만으로는 PR을 못 잡는다
- 커밋은 **Conventional Commits만** (`feat(chat): SSE 이벤트 직렬화 추가`).
  Linear 키는 브랜치명과 PR 본문(`Closes APP-69`)에서 연결되므로 커밋에 넣지 않는다
- 이슈가 "무엇"만 말하고 "어떻게"가 스펙에 없으면 `superpowers:brainstorming`부터, 스펙에 있으면 `superpowers:writing-plans` 직행
- 구현은 `superpowers:subagent-driven-development` — **구현 서브에이전트를 병렬로 띄우지 않는다**(충돌). 병렬 단위는 이슈이고 worktree로 가른다
- 역할은 `.claude/agents/`의 **planner → implementer → verifier**를 쓴다. 계약·레이어·토큰 규칙이 각 역할에 박혀 있다
- **리뷰어 dispatch 시 `.superpowers/sdd/task-N-review.md`에 판정 전문을 쓰게 지시한다.** SDD 기본 규약에는 리뷰 판정의 저장 경로가 없어서 그냥 두면 증발한다. 구현자의 `task-N-report.md`와 대칭으로 맞춘다
- 턴이 끝나면 `.claude/hooks/harness_log.py`가 대화와 `.superpowers/sdd/*.md`를 `.harness/`로 수거한다
- **하네스 구성요소(`.claude/**`, `CLAUDE.md`, `contracts/`)를 바꾸면 [`.harness/CHANGELOG.md`](.harness/CHANGELOG.md)에
  한 줄 + 버전 올림.** 세팅 원본은 `.claude/`에 그대로 있고 `.harness/`는 원장이다 ([지도](.harness/README.md))

## 문서 규약

- **compact가 기본.** 결정과 근거 한 줄이면 충분하다. 설명이 코드보다 길면 설명을 지운다.
  같은 사실을 두 문서에 적지 않는다 — 링크한다
- **예외는 `.harness/` 하나.** 요청·응답 전문과 SDD 산출물은 잘라내지 않는다 —
  이건 문서가 아니라 감사 기록이다. **GitHub에 push되므로 리포는 private을 유지한다**

## 문서 지도

| 무엇을 알고 싶은가 | 어디 |
|---|---|
| 우리가 구현할 API·SSE 이벤트 | [`contracts/`](contracts/README.md) |
| 레이어·툴체인·테스트 전략과 그 근거 | [`docs/superpowers/specs/2026-07-21-heymoa-agent-foundation-design.md`](docs/superpowers/specs/2026-07-21-heymoa-agent-foundation-design.md) |
| 그래프 런타임(멱등성·스트리밍·툴 에러)·관측·평가 | [`docs/superpowers/specs/2026-07-21-langgraph-llmops-standard.md`](docs/superpowers/specs/2026-07-21-langgraph-llmops-standard.md) |
| 3-서비스 아키텍처 근거, A1~A5 인수 기준, 스코프 아웃 | [`../docs/superpowers/specs/2026-07-21-heymoa-service-contracts-design.md`](../docs/superpowers/specs/2026-07-21-heymoa-service-contracts-design.md) |
| 채팅 전체 흐름과 실패 분기 | [`contracts/agent-chat-flow.md`](contracts/agent-chat-flow.md) |

우리가 소유하지 않는 것: public edge, 유저 인증, 비즈니스 데이터 원본(note·user·workspace),
OAuth refresh token, 잡 상태·재시도·워치독. 전부 heymoa-server 소유다.
