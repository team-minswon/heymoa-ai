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

postgres·migrate·app·devlab이 같이 뜹니다.

```bash
docker compose -f docker-compose.yml -f docker-compose.devlab.yml up --build
```

`.env`에 `COMPOSE_FILE=docker-compose.yml:docker-compose.devlab.yml`을 적어 두면
`docker compose up`만 쳐도 됩니다(`.env.example` 참고).

http://localhost:8080 을 엽니다. 호스트 8080이 이미 쓰이고 있으면 `DEVLAB_PORT=8090`처럼
옮깁니다 — 컨테이너 안쪽 주소는 그대로라 callback도 그대로입니다.

`.env`에 `OPENAI_API_KEY`가 없으면 app이 뜨다가 죽습니다(기본 compose의 주석과 같은 이유).

> `docker compose`가 예전 docker-compose 1.x로 붙는 환경에서는 이 레포의 `env_file`
> 형식(`path`·`required`)을 못 읽습니다. Compose v2를 쓰거나 `podman-compose`로 같은
> `-f` 두 개를 넘기세요.

## 띄우기 — 프로세스로 직접

app을 고치면서 볼 때는 이쪽이 빠릅니다.

```bash
docker compose up -d postgres && uv run alembic upgrade head
uv run uvicorn devlab.server:app --port 8080 --reload
HEYMOA_SERVER_BASE_URL=http://localhost:8080 INTERNAL_TOKEN=devlab \
  uv run uvicorn heymoa_ai.presentation.app:app --port 8000 --reload
```

## 무엇을 보는가

| 패널 | 무엇 |
|---|---|
| 전사 | 진행 중인 회의가 3초에 한 줄씩 자랍니다. 재생·정지·종료·리셋을 사람이 누릅니다 |
| 노트와 백엔드 호출 | ai가 당겨간 요청과 응답 본문. 매 턴 다시 당겨가는 것이 여기서 보입니다 |
| 채팅 | SSE 이벤트 8종을 종류별로. 승인 카드, keepalive 구간, 답변 밑 피드백 한 줄 |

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
