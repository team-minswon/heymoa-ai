# 답변 가능성 판단과 탐색 종료 — 구현 순서

- 이슈: [APP-1160](https://linear.app/minswon/issue/APP-1160)
- spec: docs `docs/app-1160/retrieval-stopping:projects/PRO-56-인앱-에이전트-도구와-컨텍스트/spec/APP-1160/spec.md` @ `09d5378`
- 프로젝트 브랜치: 이번 범위에서는 사용하지 않는다. 기존 PRO-56 ref의 세 변경은 dev에 이미 반영됐으며 공유 이력을 갱신하지 않는다. 사용자에게 제시한 dev 기준 착수안의 진행 지시를 적용한다.
- APP 브랜치: `feat/app-1160/retrieval-stopping` ← `origin/dev` @ `7f55dfdd`
- 병합: APP → dev squash. 제품 회귀·실제 모델 비교·검사 넷과 교차 리뷰를 거친 뒤 별도 실행한다.
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 확인 | 결과 |
|---|---|---|
| 계약 | 기존 보고와 HTTP·이벤트 형식 | `ReportOutput.exhausted`와 `ParsedReport.exhausted`는 이미 있다. `render_report`만 이를 버린다. 내부 글과 기존 prompt만 바꾸므로 API·이벤트·DB 스키마 변경은 없다. |
| 실측 | 실제 모델 기록과 대역의 경계 | 기존 architecture control에도 보고·도구·동시성 patch가 있다. 그 비교를 제품 기준선으로 쓰지 않고 순수 제품 설정에서 단계별로 다시 비교한다. |
| 경계 | 보고문 호출자와 prompt 소비 | `branches/explore.py`의 직접 결과와 계획 발견 수집 모두 `render_report`를 쓴다. loop의 기존 exhausted 종료, 참조 검증, 승인, 호출 반복 방지는 유지한다. |
| 되돌리기 | 데이터·활성 prompt | 추가 저장이 없다. 보고문과 prompt 커밋을 각각 되돌릴 수 있다. 배포·DB prompt 활성화는 이번에 하지 않으며 파일 검사만으로 운영 반영을 선언하지 않는다. |
| 열린 질문 | 실제 모델의 조기 종료·반복 감소 | 확정된 구현 방식의 미결정이 아니라 실험으로 확인할 성공 조건이다. 뒤쪽 정답·번복·새 경로·실패 반례와 반복을 함께 계측한다. |

spec 기준 `20101267`과 이 base 사이에서 아래 제품 변경 대상인 report·loop·prompts의 차이는 없다. 기존 실험 원형의 runtime patch와 도구 추가를 제품에 옮기지 않는다.

## 건드리는 것

| 파일 | 현재 | 변경 |
|---|---|---|
| `src/heymoa/infrastructure/agent/chatbot/explorers/report.py` | 보고문에서 exhausted 누락 | 기존 판단을 이번 탐색 범위의 예/아니요로 표시. true를 전체 부재, false를 필수 재위임으로 해석하지 않도록 설명 |
| `src/heymoa/infrastructure/policies/prompts.yml` | 못 찾으면 다른 목표·Agent로 다시 찾게 하는 문구 | chat/base와 탐색 3종·retry, provider 3종에서 확인 수단·근거·새 단서·부분 확인·종료·실제 수행 결과를 구체화. 기존 슬롯·도구·승인 보존 |
| `tests/unit/infrastructure/agent/chatbot/test_explorer_report.py` | 발견·범위·missing·참조 렌더 검사 | true/false 판단 전달 회귀 |
| `tests/unit/infrastructure/agent/chatbot/test_explorers.py` | 대본 기반 탐색·계획 통합 | 직접 결과와 계획 수집에 종료 판단·부분 근거가 전달되는 회귀 |
| 기존 prompt·도구 연결 검사 | 슬롯과 실제 도구 연결 확인 | 기존 검사를 실행. prompt 단어 존재로 실제 모델 행동을 증명하지 않음 |
| `src/heymoa/infrastructure/agent/chatbot/tool_output.py` | 외부 실패 안내가 같은 호출의 재시도를 권함 | 모델용 실패 안내를 보고·자료 범위·새 단서 지시와 맞춤. 실행·격리·기존 재시도 정책은 변경하지 않음 |

새 상수·클래스·port·정책·마이그레이션은 없다. 지문·조회 버전·락·조회 원장·공통 원문 전처리·턴 간 캐시는 추가하지 않는다. 읽기 실패·예산 종료는 기존 결과로 전달하고 새로운 재시도나 강제 종료 계층을 만들지 않는다.

## 순서

```mermaid
flowchart LR
 A[보고문 판단 전달] --> B[역할별 prompt]
 A --> E[단계별 동일 조건 비교]
 B --> E
 E --> T[독립 tester와 검사 넷]
 T --> R[교차 리뷰]
```

### 1. 기존 종료 판단의 보고문 전달

- `render_report`에서 exhausted를 기존 발견·범위·missing과 함께 표시한다. 별도 파싱·검증·분류는 넣지 않는다.
- 보고문 단위와 직접/계획 경로의 회귀를 확인한다. 새 검사를 수정 전 renderer로 실행해 실제 실패도 확인한다.
- 검증: `uv run pytest tests/unit/infrastructure/agent/chatbot/test_explorer_report.py tests/unit/infrastructure/agent/chatbot/test_explore_unfound.py tests/unit/infrastructure/agent/chatbot/test_explorers.py -m 'not eval and not integration and not e2e and not benchmark'`
- 되돌리기: 이 커밋만 revert한다. 실제 모델 비교에서는 prompt·도구·모델·위임·동시성을 그대로 둔다.

### 2. 역할별 확인 가능성·계속·종료 지시 정리

- 확인 수단 없는 질문은 탐색 전 종료한다. 이미 충분한 근거가 있으면 답하고, 필요한 자료만 현재 도구로 읽거나 위임한다.
- 새 항목·관계·발언 위치·수정 이력·페이지가 있을 때만 다음 확인 목적을 정한다. 검색어·목표 재표현 자체를 새 단서로 보지 않는다.
- 요약·안건·명제·전사와 사용자 역할을 구분하고 질문의 요약 한정 범위를 보존한다. 전건 요청의 완전한 확인을 일반 종료 규칙으로 생략하지 않는다.
- provider는 받은 작업·실제 제공 도구와 실행 결과만 보고한다. 없는 개인 메일함 연결·수정 이력 기능을 안내하지 않는다.
- 검증: `uv run pytest tests/unit/infrastructure/config/test_explorer_prompts.py tests/unit/infrastructure/agent/chatbot tests/integration/test_chat_explorers.py -m 'not eval and not e2e and not benchmark and not pair'`
- 되돌리기: prompt 커밋만 revert한다. 제품 코드 배포와 활성 prompt 조합의 운영 확인은 별도다.

### 2-1. 실제 실패 안내와 중복 안내의 정합성

- 역할별 prompt 뒤에도 `UNAVAILABLE`와 `chat/duplicate`가 같은 실패의 재호출·표현 변경을 권하는 경우를 확인한다. 실패를 전체 부재로 바꾸지 않고, 새 단서 없는 같은 목적의 재시도를 권하지 않는 안내로 정리한다. 호출 실행·동일 호출 감지·예외 격리는 그대로 둔다.
- 실제 근거는 외부 `parallel-eval-02/product-runs/existing4-final-01`의 검색 장애 사례다. 원시 모델 입력과 도구 사건으로 실패 안내 뒤 동일 인자 재시도와 표현 변경 재검색을 대조한다. 해당 실패 회차는 보존한다.
- 검증: 단계2 명령에 `tests/unit/infrastructure/agent/chatbot/test_tool_output.py`와 `test_direct_parallel.py`가 포함됨을 확인하고 실행한다. 같은 실제 모델 반례와 양성·뒤쪽 정답 회귀도 다시 비교한다. 안내 변경만으로 개선을 선언하지 않는다.
- 되돌리기: 안내 정정 커밋만 revert한다. 새로운 필드·상태·차단·저장·재시도 정책을 추가하지 않는다.

### 3. 동일 조건 비교와 독립 검증

- 별도 pane은 고정 base와 단계1·단계2 SHA를 비교한다. architecture condition은 적용하지 않고 기존 예산·기록을 사용한다. 기존 10 USD 상한·미확인 호출 예약을 유지한다. 예산 때문에 제품의 동시성을 변경하지 않는다.
- 답·근거, 도구·handoff·반복, 초기 조회·전사 적재/노출·바이트·비용을 각각 기록한다. 과잉 거절·뒤쪽 정답 누락·실패를 부재로 바꾸는 사례는 통과로 세지 않는다.
- tester는 직접/계획 전달, 누락·파싱 실패·부분 근거, exhausted true/false와 새 경로 회귀를 독립 확인한다. 검사 넷과 교차 리뷰를 실행한다.
- 실제 server 계약은 바뀌지 않는다. 영향받는 pair 검사도 실행 여부와 환경 실패를 별도로 기록한다. adapter 20건·v2 전체 성공으로 확대하지 않는다.

## 마지막 관문

단계2와 tester 변경을 합친 뒤 레지스트리 검증 전문을 한 번 실행하고 `uv run ruff format --check .`도 실행한다. 변경한 코드가 통과한 SHA를 리뷰한다. 실제 모델 비교가 예산·실행 조건으로 불가능하면 그 범위를 미검증으로 남기며 성공률을 만들지 않는다.

## 안 하는 것

APP-1160의 후속 v2 소비·다중 홉·고차수 정렬·Jev/reranker, 새 도구 제공/제거, 강제 순차 실행·결과 재사용, 전사 전건 통합 요약·쓰기 완료 대조 구조는 이 spec 범위의 완료로 대체하지 않는다. server·AWS·운영 prompt 활성화·병합·배포는 하지 않는다.
