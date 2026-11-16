# APP-1637 외부 의존성 연결 클래스

부모: [APP-1632](../APP-1632-heymoa-ai-refactor/plan.md). 어댑터가 연결 클래스를 받게 바꾸는 것과 비밀 일원화는 APP-1659 로 나눴다.

```mermaid
flowchart LR
    R[Runtime 연결 단계] --> D[DatabaseConnection]
    R --> E[EmbeddingConnection]
    R --> J[JudgeConnection]
    R --> V[ValkeyConnection]
    R --> S[ServerConnection]
    R --> G[GatewayConnection]
    C[확인 단계 check_all] -.동시.-> E & G
```

| 파일 | 열기 · 닫기 | 기동 확인 |
|---|---|---|
| `connections/database.py` | 동기 엔진 · 관문, `dispose` | — |
| `connections/embeddings.py` | 비동기 · 동기 풀 | 한 번 불러 빈 벡터가 아닌지 |
| `connections/judge.py` | 스위치가 켜졌을 때만 | — |
| `connections/valkey.py` | 블로킹 풀, `aclose` | — |
| `connections/server.py` | 내부 토큰 클라이언트 | — |
| `connections/gateway.py` | 모델 호출 풀(실비 장부) · 웹 검색 풀 | 정책의 모델이 게이트웨이 목록과 맞는지 |

- `Connection`(ABC: `open(stack)` · `check()`) 하나에 그 외부 시스템의 연결 · 닫기 · 확인이 있다
- 확인은 `check_all` 이 anyio task group 으로 **동시에** 부른다. 하나가 실패하면 그 예외 하나로 기동이 끝난다
- 연결을 더해도 실행기는 안 고친다. `open_connections` 의 목록에 하나 더할 뿐이다

## 실패 경로

- 열다 중간에 실패하면 앞서 연 것만 닫힌다(기존 테스트를 새 모듈로)
- 확인 둘이 동시에 돈다, 확인 하나가 실패하면 그 예외로 기동 실패
