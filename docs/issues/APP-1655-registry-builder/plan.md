# APP-1655 RegistryBuilder 와 싱글턴만 주는 Registry

부모: [APP-1632](../APP-1632-heymoa-ai-refactor/plan.md). APP-1636 에서 나눴다. 근거는 [ADR](../../decisions/2026-11-16-lifetime-by-stages.md).

```mermaid
stateDiagram-v2
    [*] --> RegistryBuilder: singleton() 으로 DB 관문 · 임베딩 원천
    RegistryBuilder --> Registry: build() — 누락 · 중복 · 순환 검사
    Registry --> [*]: get() 싱글턴 · create() 정책 값을 받은 새 인스턴스
```

| 단계 | 커밋 | 확인 |
|---|---|---|
| 1 | `injection.py`: `RegistryBuilder` · `Registry`(꺼내기만) · `Injected[T]`, `get(**given)` → `create(**values)` | 단위 |
| 2 | 부르는 자리(`connections.py` · DAO 열둘 · 조립 빌더 · 테스트 대역)를 새 이름으로 | 단위 · 통합 |
| 3 | ADR 과 결정 표 | — |

## 실패 경로

- 등록되지 않은 타입을 받는 `heymoa` 컴포넌트가 있으면 `build()` 가 `LookupError`
- 순환이면 `build()` 가 `LookupError`, 같은 타입 두 번 등록은 `ValueError`
- 완성된 `Registry` 에는 등록하는 메서드가 없다

검사 대상은 **지금 import 된 `heymoa.*` 컴포넌트**다. 시험이 일부만 등록한 등록기를 쓰면 `_COMPONENTS` 를 시험 안에서 좁힌다.
