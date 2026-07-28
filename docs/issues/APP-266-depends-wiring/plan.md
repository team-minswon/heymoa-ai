# APP-266 구현 계획

## 왜 `dependency_overrides`만으로는 안 되나

override 7개 중 라우트가 쓰는 것은 하나도 없다. 전부 **조립 시점**에 쓰인다.
테스트가 `app.state.chat_model_override`를 심어두면 `lifespan`이 그걸 읽어 그래프를 만든다.
`dependency_overrides`는 요청 스코프라 이 자리에 안 닿는다.

```mermaid
flowchart LR
    T["테스트"] -->|심음| S["app.state.*_override"]
    S -->|lifespan이 읽음| B["조립"]
    B --> Q["큐 · 승인 · 채팅"]
    R["라우트"] -->|꺼냄| Q
```

그래서 둘로 나눈다. **라우트가 쓰는 것**은 `Depends`로, **조립 자체**는 `create_app`의
인자로 뺀다. 필드 7개에 타입만 붙여 생성자 인자로 옮기면 훅을 포장한 것이라 결과가 같다.

## 구조

```mermaid
flowchart TB
    C["create_app(settings, build=...)"] --> L["lifespan<br/>조립 함수를 열고 닫는다"]
    L --> S["Services<br/>settings · queue · approvals · send_chat_message"]
    S --> D["get_queue · get_approvals<br/>get_send_chat_message · get_settings"]
    D --> R["라우트"]
    P["di.compose (프로덕션 기본값)"] -.-> C
    F["conftest.compose_fake (테스트)"] -.-> C
```

| 새로 | 무엇 |
|---|---|
| `presentation/services.py` | `Services` frozen dataclass. 라우트가 쓰는 넷 |
| `presentation/di.py`의 `compose` | `asynccontextmanager`. 자원을 만들고 `Services`를 내고 역순으로 닫는다 |
| `presentation/deps.py` | `Depends` provider 넷 |

`create_app(settings, *, build=compose)`. 인자 이름은 `build`이고 기본값이 `di.compose`다.
이 인자가 유일한 seam이다.

## 단계

1. `Services`와 `deps.py` 추가. 아직 아무도 안 쓴다
2. `di.py`에 `compose` 추가. 지금 `lifespan` 본문을 그대로 옮긴다. override 분기는 뺀다
3. `app.py`의 `lifespan`을 `compose`를 열고 닫는 것으로 줄인다. `create_app`에서 override 7개 삭제
4. 라우트 셋을 `Depends`로 바꾼다
5. `_frames`를 keepalive 루프와 종료 정리로 나눈다
6. 테스트 8곳을 `compose_fake`로 옮긴다

## 지킬 것

| 성질 | 왜 |
|---|---|
| `create_engine`·`pool.open(wait=False)`가 기동에 커넥션을 안 연다 | DB가 죽어도 헬스체크와 분석 접수는 떠야 한다 |
| 종료 시 역순 정리 (queue → pool → server_client → client → engine → flush) | 쓰는 쪽을 먼저 닫아야 한다 |
| 승인 레지스트리 인스턴스가 하나 | SSE가 `wait`하고 승인 API가 `resolve`한다. provider가 매번 만들면 안 풀린다 |
| `_frames`의 `anyio.CancelScope(shield=True)`와 소스 `aclose` | 클라이언트 절단 시 채팅 락 해제와 승인 정리가 여기 걸려 있다 |
| `asyncio.wait`를 쓰고 `wait_for`를 안 쓴다 | `wait_for`는 pending 태스크를 취소하고, 그 `CancelledError`가 승인 대기 중인 소스로 전파돼 턴이 죽는다 |
| `saver.setup()` 실패를 삼키고 기동은 계속 | DB가 죽어 있을 때 기동까지 죽이지 않는다 |

## 테스트

`compose_fake`는 `tests/integration/conftest.py`에 둔다. 테스트 대역이 테스트에 있는 것이
맞고, 프로덕션 코드에서 훅이 사라지는 것이 이 이슈의 요점이다.

각 테스트 파일의 앱 fixture는 `app.state.X = ...` 두세 줄이
`create_app(settings, build=compose_fake(...))` 한 줄로 바뀐다.

## 안 하는 것

- `Settings` 분해는 APP-272다. 여기서는 `Services`가 `Settings`를 그대로 든다
- `di.py`의 `Any`는 APP-271이다. 여기서 좁힐 수 있는 것만 좁힌다
- 그래프 조립 방식은 안 바꾼다. 조립을 **어디서** 하느냐만 바꾼다
