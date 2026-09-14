# APP-600 독립 설계검토 요청

현재 bundle hash와 frozen artifact를 기준으로만 검토합니다. `APPROVE` 뒤 artifact 또는 bundle이
바뀌면 승인은 자동으로 무효입니다. 이 요청은 smoke·provider 호출·pair 실행을 승인하지 않습니다.

```mermaid
sequenceDiagram
    participant C as Compiler
    participant S as Server snapshot
    participant A as Server apply
    C->>S: snapshot 요청
    S-->>C: snapshotKey/cutoff token 없는 snapshot
    Note over C: freshness를 입증하지 못한 CREATE는<br/>보수적으로 거절해야 합니다
    C->>C: 모든 delta의 scope·revision·citation·원자성 검증
    C->>A: 동일 prepared payload + 새 runId
    Note over C,A: 재전송은 byte-identical payload 복구일 때만<br/>같은 runId를 씁니다
    A-->>C: delta 하나가 실패하면 run 전체 거절
```

다음을 각각 `findings`에 근거와 함께 판정해 주세요.

1. 전체 compiled prompt, domain type, strict JSON Schema, validator, 정책 snapshot이 서로 모순되지 않는가
2. `snapshotKey`·cutoff token이 없는 상태에서 stale snapshot 기반 CREATE를 compiler가 충분히 막는가
3. 동일 `runId`가 payload hash를 대조하지 않는 server 계약에서 동일 prepared payload 복구에만 재사용되는가
4. delta 하나의 오류가 apply run 전체를 거절하므로 compiler가 묶음 원자성을 apply 전에 완결하는가
5. retrieval lane, reserve, 실제 index 실행, 미선언 lane 차단이 명시됐는가
6. holdout A도 같은 bundle hash에서 단일 노출·소진할지 `holdout_a_exposure`로 판정했는가
7. 실제 pair 검증이 tmpfs ephemeral compose에서만 가능하고 실제 회의 본문 외부 전송이 금지됐는가
8. `humanize-korean` v2.0.1의 전체 S1/S2 분류를 원생성 결과에 적용하고, 후처리 은폐와 의미·수치·날짜·고유명사·인용·내용 앵커 변경을 hard failure로 두었는가

결론은 `design-review.yaml`의 `status`를 `APPROVE` 또는 `REQUEST_CHANGES`로 바꾸고,
`holdout_a_exposure`를 `ENFORCE_SINGLE` 또는 `ALLOW_REUSE`로 반드시 채웁니다.
