---
date: 2026-10-03
scope: service
status: active
---

# DB 는 동기 엔진 하나와 관문 하나로 쓰고, 저장소는 어노테이션으로 주입받는다

heymoa-ai 의 DB 접근은 SQLAlchemy **동기 엔진 하나**와 관문(`persistence/database/gateway.py`)
하나를 거친다(APP-862). 저장소 메서드는 동기 함수에 `@transactional(TxSettings)` 을 달고, 관문이 그것을 스레드에서
한 트랜잭션으로 돌려 async 로 돌려준다. checkpoint 도 같은 풀을 쓰는 `PgCheckpointSaver` 다. 사용자 결정이다.

- **왜 동기인가.** async 엔진 · async 세션 팩토리 · psycopg checkpoint 풀이 나뉘어 연결이 흩어지고 관측이 안 됐다.
  경계 메서드가 동기라 안에서 LLM · 서버를 부를 수 없고, 그래서 트랜잭션이 바깥 호출을 기다리며 연결을 쥐는
  일이 구조적으로 없다.
- **오류는 우리 말로.** 관문이 DB 오류를 `Storage{Unavailable,Timeout,Conflict,Rejected}Error` 로 바꾸고, 우리
  코드의 버그(문법 · 없는 칸 · 읽기 전용 위반)는 그대로 터진다.
- **설정은 사고가 증명한 것만.** 풀은 SQLAlchemy 기본값(5 + 10), 엔진 상수는 끊긴 연결 감지(`pool_pre_ping` ·
  keepalive · `tcp_user_timeout`, APP-250)뿐이다. 풀 정책 · DB 환경변수 일곱은 지웠다. 쿼리 상한(statement
  timeout)도 두지 않는다 — 일반 풀에는 원래 없었고, 취소된 호출은 관문이 `cancel_safe` 로 끊는다.
- **어노테이션 주입.** 저장소는 `@component` 와 `Annotated[Database, Inject]` 로 싱글턴을 받고, `container()` 의
  `Registry` 가 채운다(`infrastructure/injection.py`). DI 라이브러리는 들이지 않는다.
- **측정.** 같은 부하에서 처리량 115 → 134/s, 이벤트 루프 지연 p99 304 → 72ms, checkpoint p50 2.8 → 0.4s 였고,
  실시간 작업만 걸면 GIL 경쟁으로 208 → 172/s 다(`docs/issues/APP-862-db-access-layer/docs/baseline.md`).

## 되돌리는 조건

- 실시간 lane 이 프로세스 하나의 파이썬 CPU 를 포화시키면 — 관문의 스레드 상한을 풀 크기보다 낮춰 다시 잰다.
  그래도 모자라면 lane 을 프로세스로 나눈다(async 로 돌아가지 않는다).
- 운영에서 `heymoa.db.hold` p99 가 수십 초를 넘거나 풀 대기(`StorageUnavailableError`)가 생기면 엔진에 쿼리 상한을 건다.
- 등록기가 요청 · 범위 수명까지 맡아야 하면 그때 DI 라이브러리로 올린다.
