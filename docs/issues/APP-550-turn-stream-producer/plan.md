# APP-550 — 턴 프레임을 Valkey 스트림에 쓰는 producer 와 202 응답

spec: `docs/projects/PRO-44-AgentChat-기능-Redis-Streams-로-개선/spec/APP-550/spec.md` (docs 저장소). 행동은 그 문서다.
여기는 **어느 파일에 앉히나**와 **순서**만 적는다.

## 배치

| 무엇 | 어디 | 왜 거기 |
|---|---|---|
| `TurnStream` port | `application/interfaces/turn_stream.py` | use case 가 부르는 경계. 구현을 모른다 |
| `ValkeyTurnStream` · 키 상수 | `infrastructure/persistence/turn_stream.py` | spec 은 `stream/valkey.py` 를 가리키지만 파일 하나짜리 폴더는 안 판다(rule writing-code). Postgres 락·checkpoint 가 사는 `persistence/` 가 같은 성격이다 |
| `StreamSettings` | `infrastructure/config/settings.py` · `container/config.py` | 환경변수를 읽는 자리는 config 뿐 |
| `TurnRuns` 태스크 레지스트리 | `application/services/turn_runs.py` | 순서·취소·드레인은 처리 순서(application). `wire` 는 함수로 주입 |
| `DrainingError` → 503 | `domain/exceptions.py` · `application/policies/failures.py` · `presentation/handlers.py` | 오류 envelope 을 라우트가 손으로 안 만든다 |
| 스트림 엔트리 변환 `entry_of` | `presentation/schemas/events.py` | wire 스키마가 사는 곳. `TurnRuns` 는 이 함수를 `main.py` 에서 받는다 (presentation 을 아는 자리는 `main` 뿐) |
| 202 핸들러 | `presentation/api/v1/agent_chats.py` | `sse.py` · `StreamingDep` · `X-Accel-Buffering` 삭제 |
| 드레인 | `presentation/app.py` lifespan | container 가 닫히기 **전**. `Services.turns` |
| Valkey 클라이언트 수명 | `infrastructure/container/__init__.py` | 여는 자리가 하나면 닫는 자리도 하나 |
| 근거 `read_notes` | 그래프 state 키. 오케스트레이터 `model` 노드가 state 의 것과 이번 실행의 것을 합쳐 반환, 새 턴 입력이 `{}` 로 비운다 | interrupt 뒤에는 노드가 안 돌고 `aupdate_state` 는 interrupt 를 다시 세운다(context7). 마지막에 도는 노드가 항상 `model` |
| 승인 대기 시작 시각 | interrupt payload 의 `asked_at` | 카드를 내는 순간이 정확히 그 자리다. 서브그래프 state 는 부모 snapshot 에 안 보인다 |

## 순서

```mermaid
flowchart LR
    A["1 port · 어댑터 · 설정 · Valkey fixture<br/>통합 테스트 셋"] --> B["2 TurnRuns<br/>단위 테스트"]
    B --> C["3 핸들러 202 · 503 · 드레인<br/>라우트 테스트"]
    C --> D["4 캐시 둘 → state<br/>runner 둘 테스트"]
    D --> E["5 sse · keepalive 삭제<br/>통합 테스트 스트림 읽기로"]
    E --> F["6 검사 넷 · PR"]
```

| 단계 | 초록이면 끝 |
|---|---|
| 1 | `tests/integration/test_turn_stream.py` (XRANGE 순서·필드·TTL, TTL 갱신, 취소 키) |
| 2 | `tests/unit/application/chatbot/test_turn_runs.py` (순서, 취소 뒤 aclose, append 실패 격리, drain 은 기다림) |
| 3 | `tests/unit/presentation/chatbot/test_routes.py` (202 · 404 전 · 503 · 빈 turnId 400) |
| 4 | `tests/integration/test_tool_approval.py` 의 「다른 runner 로 재개」 |
| 5 | 통합 다섯 파일이 스트림에서 읽고 초록, `grep keepalive src` 가 빈다 |
| 6 | ruff · mypy · lint-imports · `pytest -m "not eval and not e2e and not pair"` |

## 실패 경로

| 갈래 | 어디를 지나나 |
|---|---|
| `XADD` 실패 | `TurnRuns._run` 이 로그 하나 남기고 끝. `error` 프레임 시도 없음. 워치독이 굳힌다 |
| 소스(락·DB) 실패 | 첫 사건 전에 터진다. `error` 프레임을 **한 번** 시도한다 — 쓸 수 있는 자리라 종료 프레임 규약을 지킨다 |
| 취소 키 | 프레임 경계마다 `EXISTS`. 보면 `aclose` 로 세션·락 정리, 더 안 쓴다 |
| 종료 중 요청 | `TurnRuns.start` 가 `DrainingError` → 503 |
| `CancelledError` | 어디서도 안 삼킨다. drain 은 `asyncio.wait` 로 기다린다 |
