# heymoa-agent

heymoa의 AI 서비스. 설계 스펙에서는 **heymoa-ai**라 부른다 — 이름만 다르고 같은 것이다.
FastAPI + LangGraph, **내부 전용**. 브라우저는 절대 여기 직접 닿지 않는다 (auth·CORS 없음).

책임은 둘뿐이다:

1. `POST /internal/v1/analyses` — 전사 전체를 받아 202 반환 후 비동기 분석 → heymoa-server로 callback
2. `POST /internal/v1/agent-chats/{chatId}/messages` — LangGraph 루프를 SSE로 스트리밍

## 규칙 5개

1. **의존은 안쪽으로만.** LangGraph도 FastAPI도 infrastructure이고 port(Protocol) 뒤에 숨는다.
   금지 모듈 목록과 강제는 `pyproject.toml`의 import-linter 계약이 갖는다 — `uv run lint-imports`
2. **API 공통 스펙의 원본은 `../docs`의 `origin/main`이다.** 여기로 복사하지 않는다.
   **워킹 트리를 그냥 읽지 마라** — 그 리포는 남의 작업 브랜치에 체크아웃돼 있을 수 있고,
   실제로 그것 때문에 낡은 스키마로 설계를 한 번 썼다:
   `git -C ../docs show origin/main:contracts/heymoa-ai.openapi.yml`
3. **`toolCredentials`는 LangGraph `context=`(runtime context)로만 흐른다.** state는 물론
   **`configurable`에 문자열로 넣어도 checkpoint metadata에 영속화된다** — `get_checkpoint_metadata`가
   스칼라를 전부 복사한다. 로그로 나갈 땐 마스킹된 형태로만 존재한다
4. **main에서 직접 구현하지 않는다.** 이슈 1개 = worktree 1개 = 브랜치 1개 = PR 1개
5. **한국어는 어디에 쓰느냐로 말투가 갈린다.** 그리고 영어 직역투를 쓰지 않는다

   | 어디 | 말투 |
   |---|---|
   | 문서·커밋 메시지·PR 본문·이슈 | 평어 |
   | 코드 안 (docstring·주석·설정 파일 주석) | 존댓말 |
   | 사용자에게 하는 말 | 존댓말. 번역기 말투가 아니라 사람이 말하듯이 |

   직역투는 이렇게 드러난다. 전부 이 레포에서 실제로 지적받은 것이다.

   | 이렇게 쓰지 마라 | 이렇게 |
   |---|---|
   | `잡 실패` — 명사만 늘어놓은 로그 | `분석에 실패했습니다` |
   | 이슈 제목 `멱등성 캐시를 만든다` | `같은 분석 요청이 여러 번 와도 한 번만 처리한다` |
   | `~를 위한`, `~되어진`, `~에 대해` | 그냥 동사로 |
   | 주석에 무엇을 하는지만 | 왜 그렇게 했는지. 무엇은 코드에 있다 |

   이슈 제목은 **코드를 몰라도 무엇을 하는지 알아야 한다.** 기능 단위로 쓴다

## 명령어

```bash
uv sync                    # 의존성
uv run ruff check .        # 린트   (uv run ruff format . 로 포맷)
uv run mypy                # 타입   (strict)
uv run lint-imports --cache-dir .cache/import-linter   # 레이어 의존 방향
uv run pytest              # 전체   (eval 제외. 돌리려면 uv run pytest -m eval)
```

## 작업 방식

**이슈 하나를 시작하면 `working-an-issue` skill을 연다.** 선택·브랜치·설계·구현·병합의
순서와 각 단계에서 확인할 것이 전부 거기 있다. 여기 적지 않는 이유는 두 곳에 적으면 갈라지기 때문이다.

항상 걸리는 것만 남긴다.

- 이슈는 Linear(label `heymoa-ai`), PR은 GitHub. **status `Todo`인 것만 착수한다** — `Backlog`는 아직 막힌 것
- **식별자(브랜치명·파일명)는 영어만.** 문서 본문·이슈 제목·커밋 메시지는 한글
- 기본 브랜치는 **`dev`** — feature → dev PR, dev → main은 배포 시점 (heymoa-server와 동일)
- **Linear 키를 커밋 메시지에 넣지 않는다** (heymoa-server는 넣지만 우리는 안 넣는다).
  브랜치명과 PR 본문 `Closes APP-69`로 연결된다
- **LangGraph·LangChain API는 기억으로 답하지 않는다.** context7으로 문서를 당겨서 확인한다 —
  API가 자주 바뀌어서 기억은 대체로 틀리다

## 문서

- **compact가 기본.** 결정과 근거 한 줄이면 충분하다. 설명이 코드보다 길면 설명을 지운다.
  같은 사실을 두 문서에 적지 않는다 — 링크한다
- **결정을 남길 땐 `docs/decisions/`에 ADR 한 장.** frontmatter에 `scope`(harness|service)와
  `status`(active|superseded|reverted). **되돌리는 조건**을 반드시 적는다 — 그게 없으면
  잠정 결정이 영구 규칙처럼 굳는다. 색인 파일은 만들지 않는다, `ls`와 `grep`이 색인이다

| 무엇을 알고 싶은가 | 어디 |
|---|---|
| 우리가 구현할 API·SSE 이벤트 | [`../docs/contracts/`](../docs/contracts/README.md) |
| 나중에 도입할 것과 트리거 | [`docs/roadmap.md`](docs/roadmap.md) |
| 왜 이렇게 결정했나 | [`docs/decisions/`](docs/decisions/) |
| 레포 지식 구조·하네스 버전 관리 | [지식 구조 재설계](docs/superpowers/specs/2026-07-22-repo-knowledge-structure-design.md) |
| 시스템 구도·레이어·모듈 배치 | [`docs/design/architecture.md`](docs/design/architecture.md) |
| 분석 흐름 (class·sequence) | [`docs/design/analysis-sequence.md`](docs/design/analysis-sequence.md) |
| 테이블과 마이그레이션 | [`docs/design/erd.md`](docs/design/erd.md) |
| LangGraph 상태·평가·토큰 비용 | [`docs/llmops/`](docs/llmops/) |
| 하네스 현재 버전 | [`harness/v001-2026-07-22/`](harness/v001-2026-07-22/README.md) |

우리가 소유하지 않는 것: public edge, 유저 인증, 비즈니스 데이터 원본(note·user·workspace),
OAuth refresh token, 잡 상태·재시도·워치독. 전부 heymoa-server 소유다.
