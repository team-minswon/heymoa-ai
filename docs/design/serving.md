# 무엇이 앱을 띄우는가

FastAPI는 프레임워크지 서버가 아니다. 누군가 소켓을 열고 ASGI 앱을 호출해야 하는데, 그
"누군가"를 고르는 자리다. 결론부터: **uvicorn 단독, 워커 하나, Docker가 감싼다.**

## 층이 몇 개인가

혼동은 대개 층을 헷갈려서 생긴다. 셋은 서로 다른 일을 한다.

```mermaid
flowchart TB
    subgraph L3["프로세스 관리 — 죽으면 살린다"]
        direction LR
        docker["Docker restart"]
        systemd["systemd"]
        gunicorn_pm["gunicorn"]
    end
    subgraph L2["ASGI 서버 — 소켓을 열고 앱을 호출한다"]
        direction LR
        uvicorn["uvicorn"]
        granian["granian"]
        hypercorn["hypercorn"]
    end
    subgraph L1["앱 — 요청을 처리한다"]
        fastapi["FastAPI"]
    end
    L3 --> L2 --> L1
```

`gunicorn -k uvicorn.workers.UvicornWorker`가 헷갈리는 이유는 gunicorn이 3층에,
uvicorn이 2층에 동시에 있기 때문이다. gunicorn은 ASGI를 모른다. 워커 프로세스를 띄우고
감시할 뿐이고, 실제 요청은 그 안의 uvicorn이 처리한다.

## 셋의 차이

| | uvicorn 단독 | gunicorn + UvicornWorker | granian |
|---|---|---|---|
| 구현 | Python (uvloop/httptools) | Python | **Rust** |
| 역할 | ASGI 서버 | 프로세스 관리 + ASGI 서버 | ASGI/WSGI/RSGI 서버 |
| 멀티 워커 | `--workers N` | `-w N` | `--workers N` |
| graceful restart | 없음 | **있음** (`HUP`으로 무중단 교체) | 제한적 |
| 메모리 | 워커당 기준선 | uvicorn + 마스터 프로세스 | 가장 작음 |
| 의존성 | 이미 있음 | gunicorn 추가 | granian 추가 |

granian 문서는 워커를 CPU 코어 수에 맞추거나 **컨테이너당 하나**를 권한다. 스레드 옵션은
기본값을 그대로 쓰라고 못 박는다 — gunicorn·uvicorn의 숫자를 그대로 옮기지 말라는 경고가
README에 따로 붙어 있다.

## 왜 uvicorn 단독인가

**3층이 이미 있다.** Docker의 `restart: unless-stopped`가 죽은 컨테이너를 살린다. 여기에
gunicorn을 얹으면 관리자가 둘이 되고, 컨테이너가 살아 있는데 안의 워커만 죽은 상태를
Docker가 못 본다. 헬스체크로 다시 메워야 하는데 그건 Docker가 이미 하던 일이다.

**워커를 늘릴 이유가 없다.** t4g.micro는 1 GiB다. 이 앱은 워커당 200~300 MiB를 쓰고, 하는
일은 LLM 응답을 기다리는 것이라 CPU가 아니라 이벤트 루프가 병목을 정한다. 초 단위로 걸리는
LLM 호출 앞에서 서버의 요청 처리 오버헤드는 반올림하면 사라진다.

**앱 안에도 동시 실행 상한이 없다.** 겹치는 분석 실행은 연결을 쥐지 않는 실행 임대가
([ADR](../decisions/2026-09-29-analysis-run-lease.md)), 같은 채팅의 턴은 Valkey 키(`heymoa:chat-turn:{chatId}`)가 막고,
provider rate limit은 아직 잰 적이 없다 —
[ADR](../decisions/2026-07-31-no-analysis-concurrency-cap.md)에 되돌리는 조건이 있다.

**granian의 이득이 우리 병목에 안 닿는다.** 벤치마크 차이는 요청당 수백 마이크로초 수준인데
우리 응답은 초 단위다. 새 의존성과 새 실패 모드를 사는 값으로는 비싸다.

## 언제 이 결정을 뒤집나

| 신호 | 그때 무엇을 |
|---|---|
| CPU가 이벤트 루프에서 포화 (LLM 대기가 아니라) | 워커를 코어 수만큼. 먼저 인스턴스를 키운다 |
| 무중단 배포가 필요해짐 | 컨테이너를 둘 띄우고 앞에 프록시. gunicorn이 아니라 |
| 인스턴스가 여러 대가 됨 | 그때는 서버가 아니라 로드밸런서 문제다 |

셋 다 지금은 아니다. 인스턴스 한 대에 내부 트래픽만 받는다.

## Docker를 안 쓴다면

물어볼 만한 질문이라 적어둔다. Docker 없이 EC2에서 직접 띄운다면 3층을 systemd가 맡는다.

```ini
# /etc/systemd/system/heymoa-ai.service
[Service]
User=ubuntu
WorkingDirectory=/home/ubuntu/heymoa-agent
ExecStart=/home/ubuntu/heymoa-agent/.venv/bin/uvicorn \
    heymoa.main:app --host 0.0.0.0 --port 8000
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

`systemctl enable --now heymoa-ai`로 켜고 `journalctl -u heymoa-ai -f`로 본다. 2층은
그대로 uvicorn이다. 바뀌는 건 3층뿐이다.

그런데도 Docker를 쓰는 이유는 이렇다.

| | Docker | systemd + venv |
|---|---|---|
| Python 버전 | 이미지가 고정 | 호스트에 3.12를 따로 깔아야 함 |
| 의존성 격리 | 이미지 안 | venv. 호스트 apt와 섞일 여지 |
| 롤백 | 이전 이미지로 | git checkout 후 재설치 |
| 로컬과 운영의 동일성 | 같은 이미지 | 호스트마다 다름 |
| 비용 | 빌드 시간·디스크 | 없음 |

heymoa-server가 이미 Docker로 돌고 배포 방식이 같아지는 것까지 더하면 Docker가 낫다.
`uv sync --frozen`이 lock 파일대로 설치하니 이미지가 재현 가능하다.

## CI가 계약을 대조하려면 토큰이 필요하다

계약 원본은 `../docs`의 `origin/main`이고 그 리포는 private이다. CI의 기본 `GITHUB_TOKEN`
으로는 못 받아서, **`DOCS_TOKEN` 시크릿이 없으면 계약 대조 테스트가 통째로 건너뛴다** —
wire 모델이 계약과 어긋난 PR도 초록이 된다 (APP-277).

```bash
# team-minswon/docs 읽기 권한만 있는 토큰을 만들어 넣는다
gh secret set DOCS_TOKEN --repo team-minswon/heymoa-ai
```

넣으면 CI가 계약을 받고 `REQUIRE_CONTRACT_TESTS=1`로 돈다. 그때부터 skip은 실패다 —
**받아두고도 조용히 건너뛰면 검사가 도는 줄 알면서 안 도는 상태**가 되기 때문이다.

토큰이 없어도 CI는 빨개지지 않는다. 계약 검사만 예전처럼 빠진다.

## 프롬프트는 배포가 같이 올린다

코드의 `instruction` 상수는 **fallback일 뿐이다.** Langfuse에 등록된 production이 이겨서,
코드만 고치고 배포하면 **모델이 받는 지시가 안 바뀐다.** 예외도 경고도 없이 옛 프롬프트로
계속 돈다.

그래서 `.github/workflows/deploy.yml`이 **서비스가 안정된 뒤** ⑤단계 `Register prompts`에서
`register_prompts --require-keys`를 일회성 태스크로 부른다. 순서가 그런 이유는, 되돌릴 배포에서
프롬프트만 앞서가면 되살아난 옛 코드가 새 지시를 받기 때문이다. 그래서 운영 production은
**배포된 커밋의 `prompts.yml`**이다 — 브랜치에서 잰 프롬프트는 그 커밋이 배포되기 전까지 운영에 없다.
재생(`tests.replay.arms`)은 usage 기록의 `prompts` 칸에 이름별 본문 sha256을 남겨 이 대조를 사람이 하게 한다.

등록이 실패해도 **앱은 되돌리지 않는다** — Langfuse 장애로 서비스를 내릴 이유가 없다.
**다만 워크플로는 실패로 끝난다.** 되돌리지 않는 것과 성공이라고 말하는 것은 다르다.
"앱은 새것, 지시는 옛것"인 상태는 사람이 봐야 한다. 어느 쪽인지는 실패한 단계 이름이 가른다 —
`Register prompts` 앞이면 앱을, 그 단계면 Langfuse를 본다. 태스크에 키가 비어 등록을 못 한 것도
`--require-keys`가 exit 2로 실패시킨다.

손으로 돌릴 때는 `uv run python -m scripts.register_prompts`다. 멱등이라 여러 번 돌려도 되고,
Langfuse 키가 없는 환경에서는 아무것도 안 하고 exit 0으로 끝난다.

### 배포 뒤에도 주기로 대조한다

`deploy.yml`이 못 덮는 자리가 셋 남는다 — 배포 워크플로를 안 타는 기동(손으로 `compose up`,
컨테이너 재시작), 배포 사이에 Langfuse UI에서 production을 고친 경우, 프롬프트가 아예
등록된 적이 없어 매번 fallback으로 도는 상태다. 셋 다 조용하다.

그래서 Langfuse를 켠 환경에서는 앱이 **600초마다** `prompts.yml`과 production을 대조한다
(`infrastructure/llm/drift.py`). **기동을 막지 않고 경고 한 줄만 남긴다** — `resolve`가
조회 실패를 fallback으로 넘기는 것과 같은 결정이다. 첫 점검이 한 주기 뒤인 이유는 배포가
헬스체크 **뒤에** 프롬프트를 올려서, 기동 즉시 보면 정상 배포마다 갈렸다고 울기 때문이다.

```
WARNING heymoa.infrastructure.llm.drift: Langfuse production이 코드와 갈렸습니다: chat/note. `register_prompts`를 돌려야 합니다
```

**Langfuse를 못 읽은 것은 갈림으로 안 센다.** 따로 "확인 못 함"으로 세고 다른 줄로 경고한다.
장애를 드리프트로 보고하면 경고를 아무도 안 믿게 된다.

그래서 대조는 **요청 경로와 다른 원본**(`ProductionPrompts`)으로 읽는다. 요청 경로
(`LangfusePrompts`)는 조회가 흔들려도 서비스를 살리려고 캐시된 옛 값이나 코드 상수로
답하는데, 그 답으로 대조하면 Langfuse가 죽은 동안에도 계속 "같음"으로 보인다. 대조용
원본은 캐시(`cache_ttl_seconds=0`)와 fallback을 건너뛰고, 못 읽으면 "확인 못 함"이 된다.

사람이 지금 갈렸는지 보려면 `uv run python -m scripts.register_prompts --check`다. 올리지
않고 이름별로 `같음`·`갈림`·`확인 못 함`만 찍고, 갈린 것이 있으면 exit 1이다. 이 종료 코드를
읽는 파이프라인은 아직 없다 — 사람이 손으로 돌리는 진단이다.

## 지금 구성

```
Docker (restart: unless-stopped)
  └ uvicorn --host 0.0.0.0 --port 8000   워커 1
      └ FastAPI
```

`0.0.0.0`인 이유는 heymoa-server가 **다른 EC2**에서 붙기 때문이다. 인터넷 노출은
`heymoa-ai-sg`가 막는다 — 8000 인바운드가 `heymoa-app-sg`에서만 열려 있다. 로컬 compose를
따라 `127.0.0.1`로 묶으면 server가 영영 못 붙는다.

**DB 연결은 `태스크 수 × 태스크당 풀 + 서버 몫 ≤ DB 가 버틸 연결 수` 로 잡는다.** 태스크당 풀은
동기 엔진 하나의 SQLAlchemy 기본값(`pool_size` 5 + `max_overflow` 10 = 15)이고, checkpoint 도 이 풀을 쓴다(APP-862).
태스크가 둘이라 AI 몫은 2 × 15 = 30이다. 풀은 기능별로 나누지 않는다. 연결이 모자라면 기본 대기(30초) 뒤
`StorageUnavailableError` 로 그 호출만 실패하고, 대기 · 보유 시간은 `heymoa.db.wait` · `heymoa.db.hold` 로 보인다.
동시 처리는 연결이 아니라 입구가 정한다: 채팅 입장 상한 12(넘으면 0.3초 대기 뒤 429 `CAPACITY`), 분석 큐 일꾼 큐마다 2.

`--proxy-headers`는 안 쓴다. 앞에 리버스 프록시가 없어서 `X-Forwarded-*`를 신뢰할 근거가
없다. 프록시 없이 켜면 클라이언트가 헤더를 위조해 `scope["client"]`를 바꿀 수 있다.
