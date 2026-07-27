# devlab

heymoa-server 대역 + 관찰용 화면 한 장입니다. **로컬 전용이고 배포되지 않습니다.**
백엔드와 통합하기 전에, 진행 중인 회의를 상정해 어떤 데이터가 언제 오가는지 눈으로 보고
그 자리에서 피드백을 남기는 것이 목적입니다.

```mermaid
flowchart LR
    브라우저 -->|"메시지·승인·회의 제어"| devlab["devlab :8080"]
    devlab -->|"SSE 중계"| AI["heymoa-ai :8000"]
    AI -->|"노트 컨텍스트·노트 목록"| devlab
    AI -->|"분석 callback"| devlab
```

## 띄우기 — compose 한 줄

`cp .env.example .env`로 `.env`를 만들고 `OPENAI_API_KEY`를 채운 다음:

```bash
docker compose -f docker-compose.devlab.yml up --build     # postgres · heymoa-ai · devlab
```

`.env`에 `COMPOSE_FILE=docker-compose.devlab.yml`을 적어 두면 `docker compose up`만 쳐도 됩니다.
`docker` 대신 `podman-compose`로 같은 파일을 넘겨도 그대로 뜹니다.

http://localhost:8080 을 엽니다. 호스트 8080이 이미 쓰이고 있으면 `DEVLAB_PORT=8090`으로
옮깁니다(`DEVLAB_AI_PORT`·`DEVLAB_PG_PORT`도 같습니다) — 컨테이너 안쪽 주소는 그대로라
callbackUrl 검증도 그대로입니다.

`OPENAI_API_KEY`가 가짜여도 화면은 다 돕니다. 컨텍스트 조회·분석 접수·callback·SSE 배선이
전부 실물이고, LLM 호출만 `error` 이벤트와 `FAILED` callback으로 떨어집니다.
배선만 확인할 때는 이걸로 충분합니다.

> **기본 `docker-compose.yml`에 얹는 오버레이가 아니라 독립 스택입니다.** `-f`를 두 개
> 넘기지 않아도 되고, 기본 파일의 `depends_on`(한 번 돌고 끝나는 `migrate`)이 podman에서
> 의존 그래프를 못 만들어 app이 아예 안 뜨는 것도 피합니다. 여기서는 ai가 뜰 때 직접
> 마이그레이션을 돌리고 postgres가 늦게 떠도 기다립니다.

## 띄우기 — 프로세스로 직접

ai를 고치면서 볼 때는 이쪽이 빠릅니다.

```bash
docker compose -f docker-compose.devlab.yml up -d postgres && uv run alembic upgrade head
uv run uvicorn devlab.server:app --port 8080 --reload
HEYMOA_SERVER_BASE_URL=http://localhost:8080 INTERNAL_TOKEN=devlab \
  uv run uvicorn heymoa_ai.presentation.app:app --port 8000 --reload
```

## 무엇을 보는가

화면 위쪽은 흐름도입니다. `브라우저 — devlab — heymoa-ai — 바깥(LLM·도구·pgvector)` 네 자리 사이로
요청이 오른쪽, 응답이 왼쪽으로 흐르고, 실제 이벤트가 생길 때마다 패킷이 지나갑니다.
색은 요청(파랑) · 응답과 토큰(초록) · 도구(주황) · 사람의 개입(보라) · 오류(빨강)입니다.

| 패널 | 무엇 |
|---|---|
| 전사 | 진행 중인 회의가 3초에 한 줄씩 자랍니다. 재생·정지·종료·리셋과 노트별 분석 요청 |
| 요청·응답 쌍 | ai가 당겨간 요청을 턴 시작 기준 경과(`+180ms`)·상태·처리 시간과 함께. 응답 본문은 접혀 있습니다 |
| 채팅 스트림 | SSE 이벤트 8종. 도구 카드는 시작과 결과가 한 장으로 묶이고, 승인 카드는 사람을 기다립니다. keepalive 구간도 보입니다 |

`문서` 버튼(또는 `?doc=1`)을 누르면 한 턴에 무엇이 오가는지, 이벤트 8종이 무엇인지,
어떤 도구가 어디서 데이터를 얻는지가 옆에서 펼쳐집니다. 시연할 때 이것부터 띄우면 됩니다.

## 서버 없이 보여주기

`?demo=1`을 붙이면 devlab 서버 없이도 같은 화면으로 한 턴을 재생합니다 — 조회, 토큰,
도구 호출, 승인 카드까지 실제 계약의 이벤트 모양 그대로입니다. 승인 카드에서 멈추므로
사람이 눌러야 이어집니다. 렌더 코드가 실물과 같아서 설명과 구현이 갈라지지 않습니다.
서버에 못 붙으면 자동으로 이 모드로 떨어집니다.

`분석 요청`은 지금까지 공개된 전사로 `POST /internal/v1/analyses`를 부릅니다.
**LLM 과금이 붙습니다.** callback이 돌아오면 요약이 프롬프트에 실리고, 임베딩이 심겨서
`transcripts.search`가 실제 hit를 냅니다.

피드백은 `devlab/feedback.jsonl`에 쌓입니다(git 무시). 그것이 프롬프트·도구 수정의 입력입니다.

## 목데이터

`tests/eval/`의 골든 데이터셋을 그대로 씁니다 — 두 벌이 되면 갈라지기 때문입니다.
진행 중인 회의는 `tests/eval/data/long-commerce-release.json`(긴 전사),
나머지 노트는 `tests/eval/chat_data/*.json`을 제목으로 합친 것입니다.
자세한 규칙은 [`dataset.py`](dataset.py)의 모듈 docstring에 있습니다.

## 환경변수

ai와 같은 `.env`를 읽습니다. `INTERNAL_TOKEN`을 거기 적어 두면 양쪽이 자동으로 맞습니다.

| 이름 | 기본값 | 무엇 |
|---|---|---|
| `HEYMOA_AI_BASE_URL` | `http://localhost:8000` | 중계할 heymoa-ai 주소 |
| `DEVLAB_BASE_URL` | `http://localhost:8080` | callbackUrl에 실리는 우리 주소. ai의 `HEYMOA_SERVER_BASE_URL`과 같아야 합니다 |
| `INTERNAL_TOKEN` | `devlab` | ai가 실어 보내는 값과 같아야 합니다 |
| `DEVLAB_SPEED` | `3` | 전사 한 줄이 열리는 간격(초) |
