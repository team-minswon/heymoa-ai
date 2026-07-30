# heymoa-agent

heymoa의 AI 서비스다. 설계 스펙에서는 **heymoa-ai**라 부른다. 이름만 다르고 같은 것이다.
FastAPI + LangGraph, **내부 전용**. 브라우저는 절대 여기 직접 닿지 않는다 (auth·CORS 없음).

책임은 둘뿐이다:

1. `POST /internal/v1/analyses`. 전사 전체를 받아 202로 끊고, 분석이 끝나면 heymoa-server로 callback
2. `POST /internal/v1/agent-chats/{chatId}/messages`. LangGraph 루프를 SSE로 스트리밍

## 규칙 5개

1. **의존은 안쪽으로만.** LangGraph도 FastAPI도 infrastructure이고 port(Protocol) 뒤에 숨는다.
   무엇을 import하면 안 되는지는 `pyproject.toml`의 import-linter 계약이 갖는다. `uv run lint-imports`로 확인한다
2. **API 공통 스펙의 원본은 `../docs`의 `origin/main`이다.** 여기로 복사하지 않는다.
   **워킹 트리를 그냥 읽지 마라.** 그 리포는 남의 작업 브랜치에 체크아웃돼 있을 수 있다.
   실제로 그것 때문에 낡은 스키마로 설계를 한 번 썼다.
   **`origin/main` ref 자체도 낡는다. 읽기 전에 fetch한다.** 안 하면 병합된 계약 변경이
   안 보여서, 우리 코드가 계약을 어긴 것처럼 보인다. 실제로 그렇게 진단해서 없는 문제를
   남의 리포에 이슈로 팔 뻔했다
   ```bash
   git -C ../docs fetch origin -q
   git -C ../docs show origin/main:develop/MVP1/contracts/openapi3-ai.yml
   ```
3. **`toolCredentials`는 LangGraph `context=`(runtime context)로만 흐른다.** state는 물론
   **`configurable`에 문자열로 넣어도 checkpoint metadata에 영속화된다.**
   `get_checkpoint_metadata`가 스칼라를 전부 복사하기 때문이다. 로그에는 마스킹된 형태만 남는다
4. **main에서 직접 구현하지 않는다.** 이슈 1개 = worktree 1개 = 브랜치 1개 = PR 1개
5. **문체는 표면으로 가릅니다.** 사람에게 말을 거는 표면(이슈·PR 본문·커밋 메시지·리뷰·대화·
   코드 주석·docstring·사용자에게 보이는 문자열)은 **존댓말**입니다.
   `docs/`의 설명 산문(spec·plan·ADR·design·llmops·archive)은 **평어가 기본이고, 문체를
   리뷰에서 지적하지 않습니다** — 기존 문서가 섞여 있어 통일 재작성은 하지 않습니다.
   영어를 직역한 말투를 쓰지 않습니다

## 명령어

```bash
uv sync                    # 의존성
uv run ruff check .        # 린트   (uv run ruff format . 로 포맷)
uv run mypy                # 타입   (strict)
uv run lint-imports --cache-dir .cache/import-linter   # 레이어 의존 방향
uv run pytest              # 전체   (eval 제외. 돌리려면 uv run pytest -m eval)
uv run pytest -m "not eval and not integration and not e2e"   # 단위만. not eval을 반드시 적는다
uv run python -m scripts.harness_loop work   # 무인 루프: Todo 큐→PR (LINEAR_API_KEY 필요)
uv run python -m scripts.harness_loop land   # merge flow: 리뷰 통과 PR 자동 merge (키 필요, 하네스 PR은 번호 명시)
# 키 없이 세션에서 돌릴 땐 harness-work skill (전후는 세션, 중간만 run-one)
```

## 작업 방식

**이슈 하나를 시작하면 `working-an-issue` skill을 연다.** 선택·브랜치·설계·구현·병합의
순서와 각 단계에서 확인할 것이 전부 거기 있다. 여기 적지 않는 이유는 두 곳에 적으면 갈라지기 때문이다.

항상 걸리는 것만 남긴다.

- **주석은 그 코드가 사는 계층의 말로만 쓴다.** 타입 체커·린터·라이브러리 내부 사정을
  코드 옆에 옮겨 적지 않는다. mypy가 왜 못 좁히는지, 어느 오버로드가 안 맞는지는
  코드를 읽는 사람에게 필요한 정보가 아니다. 그 자리에는 **이 코드가 무엇을 하려는지**를
  한 줄로 적는다. 설계 근거는 `docs/`로, 경위는 git으로 보낸다.
  라이브러리 문서를 인용하지 않는다. 설명이 코드보다 길면 주석이 아니라 문서다
- **`pytest -m`을 직접 주면 `addopts`의 `not eval`이 풀려서 과금되는 eval이 같이 돈다.**
  마커를 줄 때는 `not eval`을 항상 같이 적는다 (위 명령어 참고)
- 이슈는 Linear(label `heymoa-ai`), PR은 GitHub. **status `Todo`인 것만 착수한다.** `Backlog`는 아직 막힌 것이다
- **식별자(브랜치명·파일명)는 영어만.** 문서 본문·이슈 제목·커밋 메시지는 한글
- **제목(PR·squash·커밋)은 명사형으로 끝낸다.** 서술어는 본문에. Linear가 PR 제목을 이슈에
  붙여서 서술어 제목은 목록에서 튄다. `feat: … checkpointer 추가`(O), `… 붙입니다`(X).
  `working-an-issue` skill의 "명사형 제목"에 표가 있다
- 기본 브랜치는 **`dev`**다. feature는 dev로 PR을 올리고, dev에서 main으로는 배포할 때 올린다(heymoa-server와 같다)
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
  그게 없으면 잠정 결정이 영구 규칙처럼 굳는다. 색인 파일은 만들지 않는다. `ls`와 `grep`이 색인이다

| 무엇을 알고 싶은가 | 어디 |
|---|---|
| 우리가 구현할 API·SSE 이벤트 | [`../docs/contracts/`](../docs/contracts/README.md) |
| 나중에 도입할 것과 트리거 | [`docs/roadmap.md`](docs/roadmap.md) |
| 왜 이렇게 결정했나 | [`docs/decisions/`](docs/decisions/) |
| 레포 지식 구조·하네스 버전 관리 | [지식 구조 재설계](docs/archive/2026-07-22-repo-knowledge-structure.md) |
| 시스템 구도·레이어·모듈 배치 | [`docs/design/architecture.md`](docs/design/architecture.md) |
| 분석 흐름 (class·sequence) | [`docs/design/analysis-sequence.md`](docs/design/analysis-sequence.md) |
| 테이블과 마이그레이션 | [`docs/design/erd.md`](docs/design/erd.md) |
| LangGraph 상태·평가·토큰 비용 | [`docs/llmops/`](docs/llmops/) |
| 하네스 현재 버전 | [`harness/v003-2026-07-25/`](harness/v003-2026-07-25/README.md) |

우리가 소유하지 않는 것: public edge, 유저 인증, 비즈니스 데이터 원본(note·user·workspace),
OAuth refresh token, 잡 상태·재시도·워치독. 전부 heymoa-server 소유다.
