# heymoa-ai

heymoa의 AI 서비스. FastAPI + LangGraph, **내부 전용** — heymoa-server만 호출한다.

1. `POST /internal/v1/analyses` — 전사 분석 (202 + callback)
2. `POST /internal/v1/agent-chats/{chatId}/messages` — agent 채팅 (SSE 스트리밍)

## 준비

[uv](https://docs.astral.sh/uv/)와 Docker가 필요하다. 파이썬은 uv가 알아서 받는다(3.12).

```bash
uv sync                  # 의존성 (dev 포함)
cp .env.example .env     # OPENAI_API_KEY만 채우면 나머지는 기본값으로 돈다
```

## 로컬 구동

**전부 컨테이너로** — 마이그레이션까지 알아서 돈다. compose가 `.env`를 읽는다.

```bash
docker compose up --build      # http://localhost:8000
```

**앱만 로컬에서** — 코드를 고쳐가며 볼 때. Postgres만 띄우고 나머지는 호스트에서 돈다.

```bash
docker compose up -d postgres
uv run alembic upgrade head                                    # 스키마
uv run uvicorn heymoa_ai.presentation.app:app --reload         # http://localhost:8000
```

문서는 <http://localhost:8000/docs>, liveness는 `curl localhost:8000/health`.

### 분석 한 번 돌려보기

결과는 응답이 아니라 `callbackUrl`로 간다. 받을 곳을 먼저 열어둔다.

```bash
nc -l 9000                     # 별도 탭. 콜백 POST가 그대로 찍힌다
```

```bash
curl -X POST localhost:8000/internal/v1/analyses \
  -H 'Content-Type: application/json' \
  -d '{
    "analysisId": "01JABCDEFGHIJ",
    "noteId": "01JKLMNOPQRST",
    "callbackUrl": "http://localhost:9000/internal/v1/callbacks/analyses/01JABCDEFGHIJ",
    "participants": ["민수"],
    "segments": [{"text": "배포 스크립트 고치자", "startMs": 0, "endMs": 1200, "speaker": "민수"}]
  }'
```

즉시 `202 {"analysisId": ..., "status": "ACCEPTED"}`가 오고, 몇 초 뒤 `nc` 쪽에 결과가 찍힌다.
`analysisId`는 멱등성 키다 — 같은 값으로 다시 부르면 LLM을 다시 돌리지 않고 보관된 결과를 재발송한다.

### 무슨 일이 있었는지 보기

로그는 서비스 흐름을 본다 — 접수·완료·실패. `analysis_id`로 이어진다.

```
2026-07-22 21:40:11 INFO    heymoa_ai.presentation.api.analyses  분석을 접수했습니다: analysis_id=01JABC ...
2026-07-22 21:40:38 INFO    heymoa_ai.application.use_cases.run_analysis  분석을 마쳤습니다: analysis_id=01JABC elapsed=12.3s ...
```

접수와 완료의 시각 차이에서 `elapsed`를 빼면 큐에서 기다린 시간이다.
레벨은 `LOG_LEVEL`로 바꾼다.

그래프 안에서 무슨 일이 있었는지(노드별 소요·토큰, 상태 전이)는 Langfuse가 본다.
키가 곧 스위치다 — 기본은 꺼져 있고, `.env`에 키를 채우면 켜진다.

```bash
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_BASE_URL=https://cloud.langfuse.com
LANGFUSE_ENVIRONMENT=development
```

Langfuse에서 `run_key`로 찾는다 — 로그의 `analysis_id`와 같은 값이다.
`feature`는 `analysis`(분석)와 `chat`(나중에 붙을 채팅 agent)을 가른다.
**켜면 전사 원문과 요약이 Langfuse로 나간다.** 운영 도입은 그 판단이 끝난 뒤에 한다.

## 테스트

```bash
uv run pytest                  # 전체 (eval 제외)
uv run pytest tests/unit       # 빠른 것만. 아무것도 안 띄운다
uv run pytest -m eval          # LLM 품질 평가. 과금된다
```

계층은 디렉토리로 나뉘고 마커는 자동으로 붙는다 — `tests/unit` 경로로도 `-m "not e2e"`로도 고를 수 있다.

- `unit` — 아무것도 안 띄운다
- `integration`·`e2e` — Postgres가 필요하다. `TEST_DATABASE_URL`이 있으면 그 DB를 쓰고,
  없으면 testcontainers가 컨테이너를 띄운다(Docker 데몬이 떠 있어야 한다).
  이미 `docker compose up -d postgres`로 띄워뒀다면 그걸 재사용하는 게 훨씬 빠르다:

  ```bash
  TEST_DATABASE_URL=postgresql+psycopg://heymoa:heymoa@localhost:5432/heymoa_ai uv run pytest
  ```

- `eval` — `OPENAI_API_KEY`가 없으면 통째로 건너뛴다. 기본 실행에서는 제외돼 있다

## 검사

```bash
uv run ruff format . && uv run ruff check .                  # 포맷 · 린트
uv run mypy                                                  # 타입 (strict)
uv run lint-imports --cache-dir .cache/import-linter         # 레이어 의존 방향
```

| | |
|---|---|
| 규약·명령어 | [CLAUDE.md](CLAUDE.md) |
| 우리가 구현할 계약 | [../docs/contracts/](../docs/contracts/README.md) |
| 구조·흐름·ERD | [docs/design/](docs/design/architecture.md) |
| 나중에 도입할 것 | [docs/roadmap.md](docs/roadmap.md) |
| 결정 이력 | [docs/decisions/](docs/decisions/) |
| 개발 하네스 | [harness/v001-2026-07-22/](harness/v001-2026-07-22/README.md) |

agent 채팅(2번)은 아직 스키마만 있다.
