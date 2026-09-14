# heymoa-ai

heymoa의 AI 서비스. FastAPI + LangGraph, **내부 전용** — heymoa-server만 호출한다.

1. `POST /internal/v1/meeting-analyses` — 회의 뒤 분석 (202 + callback)
2. `POST /internal/v1/agent-chats/{chatId}/messages` — agent 채팅 (SSE 스트리밍)
3. `POST /internal/v1/agent-chats/{chatId}/approvals/{approvalId}/resolve` — 쓰기 도구 승인·거절 (SSE 재개 스트림)

## 준비

[uv](https://docs.astral.sh/uv/)와 Docker가 필요하다. 파이썬은 uv가 알아서 받는다(3.12).

```bash
uv sync                  # 의존성 (dev 포함)
cp .env.example .env     # LLM_API_KEY만 채우면 나머지는 기본값으로 돈다
```

## 로컬 구동

**전부 컨테이너로** — 마이그레이션까지 알아서 돈다. compose가 `.env`를 읽는다.

```bash
docker compose -f infra/compose.local.yml up --build   # http://localhost:8000
```

**앱만 로컬에서** — 코드를 고쳐가며 볼 때. Postgres만 띄우고 나머지는 호스트에서 돈다.

```bash
docker compose -f infra/compose.local.yml up -d postgres
uv run alembic upgrade head                        # 스키마
uv run uvicorn heymoa.main:app --reload            # http://localhost:8000
```

문서는 <http://localhost:8000/docs>, liveness는 `curl localhost:8000/health`.

### 무슨 일이 있었는지 보기

로그는 서비스 흐름을 본다 — 접수·완료·실패. 회의 분석은 `run_id`로 이어진다.
레벨은 `LOG_LEVEL`로 바꾼다.

그래프 안에서 무슨 일이 있었는지(노드별 소요·토큰, 상태 전이)는 Langfuse가 본다.
키가 곧 스위치다 — 기본은 꺼져 있고, `.env`에 키를 채우면 켜진다.

```bash
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_BASE_URL=https://cloud.langfuse.com
LANGFUSE_ENVIRONMENT=development
```

Langfuse에서 `run_key`로 찾는다 — 회의·프로젝트 분석은 로그의 `run_id`와 같은 값이다.
`feature`는 `meeting_relations`처럼 분석 영역마다 갈리고 `chat`(agent 채팅)과 구분된다.
**켜면 전사 원문과 요약이 Langfuse로 나간다.** 운영 도입은 그 판단이 끝난 뒤에 한다.

## 테스트

```bash
uv run pytest                  # 전체 (eval 제외)
uv run pytest tests/unit       # 빠른 것만. 아무것도 안 띄운다
uv run pytest -m eval          # LLM 품질 평가. 과금된다
```

계층은 디렉토리로 나뉘고 마커는 자동으로 붙는다 — `tests/unit` 경로로도 `-m "not e2e"`로도 고를 수 있다.
**`-m`을 직접 주면 기본 실행의 `not eval`이 풀린다.** 마커를 줄 때는 항상 같이 적는다.

```bash
uv run pytest -m "not eval and not integration and not e2e"
```

- `unit` — 아무것도 안 띄운다. `src/`의 모듈 하나에 테스트 파일 하나다.
  `scripts/`는 사람이 직접 돌리는 자리라 여기 안 걸린다
- `integration`·`e2e` — Postgres가 필요하다. **미리 띄울 것 없이 `uv run pytest`면 된다.**
  준비 코드가 `infra/compose.test.yml`을 띄우고 끝나면 내린다(Docker 데몬만 떠 있으면 된다).
  포트가 겹치면 `TEST_POSTGRES_PORT`로 옮긴다.

  이미 띄워둔 DB를 쓰려면 `TEST_DATABASE_URL`을 준다. 그러면 컨테이너를 안 띄운다.
  개발용 `compose.local.yml`을 여기 쓰지 마라 — 테스트가 그 DB를 `TRUNCATE`한다.

- `evaluation` — 출력이 충분히 좋은가를 잰다. `LLM_API_KEY`가 없으면 통째로 건너뛴다.
  **폴더는 `evaluation`이고 마커는 `eval`이다.** 돌리는 법은
  [tests/evaluation/README.md](tests/evaluation/README.md)

공용 자료는 계층 밖에 있다 — `tests/factories/`(테스트 데이터)와 `tests/doubles/`(port 대역).

## 검사

```bash
uv run ruff format . && uv run ruff check .                  # 포맷 · 린트
uv run mypy                                                  # 타입 (strict)
uv run lint-imports --cache-dir .cache/import-linter         # 레이어 의존 방향
```

| | |
|---|---|
| 문서 색인 | [docs/README.md](docs/README.md) |
| 규약·명령어 | [CLAUDE.md](CLAUDE.md) |
| 우리가 구현할 계약 | [../docs/contracts/](../docs/contracts/README.md) |
| 개발 하네스 | [harness/current/](harness/current/README.md) |
