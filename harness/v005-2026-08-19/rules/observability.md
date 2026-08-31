# 관측 제약 — 재지 않은 기능은 미완성입니다

관측의 공용 코드(observer·meter·tracing)는 `infrastructure/observability/` 에
삽니다. 실행 코드가 관측을 어느 모양으로 만나는지는 아래 「메트릭 규율」의
두 모양이 정합니다.

## 계측 대상은 목록으로 정합니다

모든 함수가 대상이 아닙니다. 계측 의무가 걸리는 것은 넷입니다.

1. **경계 I/O** — server HTTP 호출, DB 질의, 모델·임베딩 호출
2. **백그라운드 cycle** — 폴링 tick, 워커 루프
3. **큐·배치 소비** — 배치 마감, apply, callback
4. **정책 상수가 걸린 판정** — threshold·상한이 실제로 어떻게 작동하는지

순수 변환 함수는 대상이 아닙니다. 위 넷에 드는 새 경로가 성공·실패·소요 시간
없이 PR 에 오면 미완성입니다.

- **실패에는 `error_type` 라벨이 필수입니다.** 실패가 `error_type=none` 으로
  집계돼 진단이 막힌 전례가 둘 있습니다. APP-466 짝 실행에서 `AuthenticationError`
  가 none 으로 집계된 관측 결함(그 회차 review 기록)과, apply 거절이 로그에 안
  보인 APP-506 이슈 본문의 공백입니다. 실패를 분류해 반환하면
  ([`contracts.md`](contracts.md)) 그 분류가 그대로 라벨입니다.
- **취소는 성공도 실패도 아닌 별도 outcome 입니다.** 취소된 외부 호출이 `ok` 로
  계측되면 통계가 거짓이 됩니다. outcome 라벨은 success·failure·cancelled 셋입니다.
- **정책의 지배 변수를 잽니다.** 배치 정책의 지배 변수가 모델 왕복 시간이라서
  커서를 ai 가 가진 것이고, 그 논리는 왕복 시간을 재고 있을 때만 성립합니다.

## 메트릭 규율 — 이 레포의 두 모양 중 하나를 씁니다

새 관측은 기존 두 경로 중 하나를 따르고, 셋째 모양을 만들지 않습니다.

| 모양 | 어디에 | 예 |
|---|---|---|
| 보고 → observer | 배치·폴링 lane | `DispatchTickReport` → `LiveDispatchObserver` |
| runtime context 의 metrics | 그래프 노드 | `runtime.context.metrics` (analysis/section.py) |

observer 모양이 기본값입니다. 실행이 보고를 만들고 observer 가 메트릭으로 바꾸면
단위 테스트가 관측 없이 돌고 백엔드 교체가 한 파일로 끝납니다. 노드처럼 실행
프레임워크가 context 를 이미 들고 있는 자리만 둘째 모양을 씁니다.

- **이름은 용어집 어휘로** 짓습니다. 메트릭 이름의 은유는 대시보드에서 십 년 삽니다.
- 반복 실패 로그는 접습니다. 유형이 바뀔 때만 냅니다 ([`concurrency.md`](concurrency.md)).
- 비밀·전사 본문을 로그와 trace 에 싣지 않습니다. 마스킹된 형태만 남깁니다.

## LLM 호출 관측

- 모델 호출에는 trace 가 남아야 합니다 (`observability/tracing.py` 경유).
  프롬프트 버전·드리프트 감지는 `llm/` 의 기존 경로를 쓰고 새 벌을 만들지 않습니다.
- eval 로 재는 품질과 운영 메트릭으로 재는 반응성을 섞지 않습니다 — 전자는 과금이
  걸린 별도 마커입니다 ([`testing.md`](testing.md)).

**위반 신호**: 장애 재현을 로그 대신 추측으로 한다 · 계측 대상 넷에 드는 경로의
PR 인데 수치가 없다 · 위 두 모양 밖의 셋째 관측 모양이 diff 에 있다 · 취소가
success 나 failure 로 집계된다.
