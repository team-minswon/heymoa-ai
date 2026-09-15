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
6. holdout A/B를 같은 bundle hash에서 단일 노출·소진하고 STARTED 뒤 실패·취소도 소비로 유지하는가
7. 실제 pair 검증이 tmpfs ephemeral compose에서만 가능하고 실제 회의 본문 외부 전송이 금지됐는가
8. `humanize-korean` v2.0.1의 전체 S1/S2 분류를 원생성 결과에 적용하고, 후처리 은폐와 의미·수치·날짜·고유명사·인용·내용 앵커 변경을 hard failure로 두었는가
9. holdout A/B 각 111건이 exact conditional McNemar의 α=0.05·power=0.80 가정과 계산에 묶이고 source project/meeting group이 서로 겹치지 않는가
10. lane adapter·dispatch 구현과 `BenchmarkSettings.live`가 runtime hash에 들어가며 label-only lane이 차단되는가
11. `output-schema.json`이 현재 `build_output_schema` 결과와 정확히 같고 승인 외 gate가 정상 smoke_1을 막지 않는가
12. 226건이 숫자 치환 template가 아니라 kind·CREATE/UPDATE/RETRACT/REAFFIRM/RESOLVE·다중 batch·교차 batch·speakerless·긴 문맥을 균형 있게 포함하며 A/B의 normalized template와 scenario family가 겹치지 않는가
13. paired S0 baseline, comparison kind, criteria, `live-batch` rubric, 독립 judge, 정량 threshold, comparison identity가 holdout gate에 묶이고 A의 `PROVISIONAL_ADOPT` 전에는 B가 열리지 않는가
14. assembly부터 classifier·graph·resolver·validator·output compiler·정책·채점·lockfile까지 파일별 source manifest로 고정돼 한 파일 변조도 막는가
15. expectation JSON 전체(events·final·forbid·coverage·why)가 index와 dataset fingerprint에 들어가고 채점 구현도 source manifest에 포함되는가
16. 합성 표본의 통계적 독립과 실제 회의 외적 타당성 한계를 hypothesis·limitation으로 명시해 McNemar power를 과장하지 않는가
17. preflight·grading이 현재 phase의 transcript·expectation만 열고 다른 partition bytes를 건드리지 않는가
18. A 판정이 같은 성공 FINISHED run의 정규 JSON evidence·결과 bytes·11개 계산 threshold에 묶여 임의 SHA나 status로 위조되지 않는가
19. grading이 runner manifest의 expectation·judge·rubric·comparison binding을 실제 소비 시 다시 대조하고 hash 가능한 영수증을 남기는가
20. scenario family가 topic·이름·수치가 아닌 실제 발화 구조 signature이며 CORRECT와 AMEND의 문장·citation 의미가 다른가
21. AST import closure가 index·server snapshot·live client·grading context/seats·DTO validator를 포함하고 누락을 자동 검출하는가
22. 같은 111개 case의 성공·canonical bytes SHA·code revision·runtime binding baseline이 없으면 A 예약 전에 차단되는가
23. 11개 metric을 case별 raw correctness·품질·latency·usage와 baseline/grading bytes에서 코드로 산정하며 호출자 all-pass aggregate 주입을 거절하는가
24. 호출자가 `CandidateMeasurements`나 case metric을 넘길 API가 없고, 빈 grades·claims·rule-checks·grading 또는 불완전 provider usage가 evidence 생성을 막는가
25. `baseline-definition.yaml`의 S0 lane·runtime binding을 정상 runner가 manifest에 남기며 paired baseline writer가 revision·runtime hash를 호출자에게서 받지 않는가
26. runtime-loaded `decomposition.md`·`label.md`를 포함한 claim prompt와 `scale.yaml`이 source manifest 및 grading binding에 들어가 bytes 변조를 막는가
27. grading 직전에 claim judge·context lines·phase transcript content SHA를 다시 대조해 임의 judge, `live_context_lines=0`, transcript 교체를 거절하는가
28. numeric boundary·omitted subject·late correction이 각각 실제 비교 수치·주어 없는 조건문·중간 정정 뒤 보류 발화로 구현됐는가
29. 군집 규칙이 개별 test 문장 대신 의미 anchor와 담화 기능을 요구하고, 제안 응답·질문 응답·정정·조건·근거는 회수하면서 주제·entity·인접성·유사도만으로 관계를 덧붙이지 않는가

결론은 `design-review.yaml`의 `status`를 `APPROVE` 또는 `REQUEST_CHANGES`로 바꾸고,
`holdout_a_exposure`는 `ENFORCE_SINGLE`만 허용됩니다.
