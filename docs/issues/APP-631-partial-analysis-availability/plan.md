# 부분 반영 회의와 Agent 읽기의 가용성 복구 — 구현 순서

- 이슈: [APP-631](https://linear.app/minswon/issue/APP-631)
- spec: docs `origin/docs/app-631/partial-analysis-availability:projects/PRO-34-회의-결과-확정과-프로젝트-연결/spec/APP-631/spec.md` @ `e1da914`
- 프로젝트 브랜치: `pro-34/회의-결과-확정과-프로젝트-연결` ← `dev`
- APP 브랜치: `fix/app-631/partial-analysis-availability` ← `pro-34/회의-결과-확정과-프로젝트-연결`
- 병합: APP → PRO는 squash, PRO → dev는 rebase. 각 단계의 검증과 사용자 diff 검토를 거친다.
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`
- 코드 기준: `origin/pro-34/회의-결과-확정과-프로젝트-연결 @ d4b7cecddc9ce74dae073ce362461aab331aeaa1`

구현은 heymoa-ai 안에서 실패 범위를 줄이는 데 한정한다. 부분 반영은 전사 원본의 실패가 아니므로 준비 판정에서 읽힌 구간으로 인정한다. 회의 분석 모델의 일시 실패는 YAML 예산 안에서 먼저 복구하고, 그래도 소진된 선택 호출만 격리한다. 회의 분석의 독립 영역과 `RELATIONS` 안의 회의 관계·담당/기한·프로젝트 대비 결과는 이미 얻은 결과를 뒤의 선택적 실패가 지우지 않게 조립한다. Agent의 워크스페이스 목록과 선택 회의록은 자료 단위로 실패를 표현하고 모델 응답은 계속한다.

AI → App Server 읽기 retry는 두 읽기 경계가 공유하는 한 helper에 둔다. 정책 값은 `src/heymoa/infrastructure/policies/heymoa.yml`이 정본이고 애플리케이션 정책 모델을 거쳐 주입한다. 연결 실패·시간 초과·5xx만 제한된 backoff로 다시 읽으며 4xx, 깨진 성공 봉투, 스키마 위반, 참조 불일치는 즉시 실패한다. callback, 분석 요청 재실행, 실시간 apply와 lane 상태 전이에는 이 retry를 적용하지 않는다.

구형 대화의 TSID는 새 모델 입력에 다시 노출하지 않는다. 현재 `ChatReferences` 번호표에 이미 등록된 값과 정확히 일치하는 TSID만 기존 번호의 별칭으로 해석하고, 번호표를 추가하거나 외부 조회 범위를 넓히지 않는다. checkpoint 복구는 표와 항목마다 검증해 손상된 값 하나가 Agent 턴 전체를 끝내지 않게 한다.

```mermaid
flowchart LR
    A["1. 부분 반영 준비 판정"] --> B["2. 회의 하위 결과 격리"]
    C["3. YAML retry 정책과<br/>Agent 자료 격리"] --> D["4. 번호표 복구와<br/>구형 TSID 호환"]
    B --> E["마지막 검사 넷"]
    D --> E
    A --> C
```

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | docs `origin/main @ 971a12a`의 `contracts/server-ai.md`와 `contracts/agent-chat-flow.md`를 확인했다. 분석의 202·영역별 callback, Agent의 SSE 종료·도구 실패 표현, AI → server 내부 토큰은 그대로 유지한다. 요청·callback·SSE 스키마 변경은 없다. |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | spec에 기록된 운영 노트 `0RMA37K4SKRZT`의 두 수동 요청은 모델 호출 전 `NEW_SOURCE_REQUIRED`로 끝났고 `PARTIAL_RECORDED` 두 구간이 있었다. 최근 종료 회의 표본 수치는 이슈 조회 시점의 표본으로만 사용하며 일반 발생률이나 retry 상수의 근거로 확장하지 않는다. |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | `MeetingReadinessCheck`, `MeetingGeneration`, `generate_relations_drafts`, `HttpContextSource`, `knowledge_request`, `Scoped`, `notes_read`, `ChatReferences`와 `OrdinalTable` 사용처를 확인했다. 실시간·회의·프로젝트·Agent의 번호표 생성과 역해석 테스트를 함께 묶고, retry 정책의 조립 호출자와 테스트 대역을 갱신한다. DB·checkpoint 스키마 마이그레이션은 없다. |
| 되돌리기 | 복구 비용은 얼마인가 | 데이터와 외부 계약을 바꾸지 않아 APP 커밋들을 되돌리면 이전 판정으로 돌아간다. 새 분석 결과와 기존 checkpoint는 현재 형식으로 남고 읽을 수 있다. YAML retry 예산은 코드 롤백 없이도 정책 파일에서 줄일 수 있으나 배포는 필요하다. |
| 사람에게 물은 것 | spec의 열린 질문에 답이 났나 | 사용자는 AI만 수정하고, 회의를 절대 중단하지 않으며, 부분 결과를 제공하고, 일시 실패에는 retry를 적용하고, retry 값을 YAML로 분리하라고 확정했다. 구형 TSID는 현재 권한·번호표와 정확히 일치할 때만 허용한다. 열린 질문은 없다. |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/application/services/meeting_readiness.py` | `APPLIED`만 성공 구간으로 세어 `PARTIAL_RECORDED`에 후속 복구를 요구한다 | `PROCESSED` 시도와 정확히 맞는 `APPLIED`·`PARTIAL_RECORDED`를 읽힌 구간으로 세고 거절·포기·진행 중·구간 누락은 계속 실패시킨다 |
| `src/heymoa/application/services/meeting_relations_generation.py` | 담당/기한 생성, 프로젝트 지식 수집, 프로젝트 대비 중 하나가 실패하면 앞서 만든 회의 관계와 다른 하위 결과를 모두 버린다 | 기본 회의 관계만 필수로 두고 담당/기한과 프로젝트 대비를 각각 빈 선택 결과와 구조화 로그로 격리한다 |
| `src/heymoa/application/services/meeting_generation.py` | `RELATIONS` 조립 실패가 요약까지 같은 실패로 만든다 | 사용 가능한 회의 관계 그래프가 만들어진 경우 선택적 하위 실패와 무관하게 관계 결과와 요약을 계속 만든다 |
| `src/heymoa/application/policies/meeting_analysis.py`, `src/heymoa/infrastructure/policies/meeting-analysis.yml` | 회의 모델 호출은 SDK retry를 0으로 고정하고 호출 단위 복구 정책이 없다 | 일시 실패의 시도 상한과 backoff를 YAML에서 검증·주입한다 |
| `src/heymoa/infrastructure/agent/analysis/meeting.py` | 시간 초과·연결·provider 5xx/혼잡도 한 번 실패하면 즉시 영역 실패가 된다 | 구조화 출력 파싱 전 모델 호출만 제한 재시도하고 결정적 실패는 즉시 돌려준다 |
| `src/heymoa/application/policies/runtime.py` | App Server 읽기의 retry 정책 타입이 없다 | 시도 상한과 backoff를 검증하는 불변 정책 모델을 추가한다 |
| `src/heymoa/infrastructure/policies/heymoa.yml` | App Server 읽기 retry 값이 없다 | 컨텍스트·프로젝트 지식 읽기가 공유하는 retry 정책 값을 둔다 |
| `src/heymoa/infrastructure/policies/loading.py` | manifest가 server 읽기 정책을 적재하지 않는다 | YAML 정책을 `Policies`로 적재해 조립에 전달한다 |
| `src/heymoa/infrastructure/server/read_retry.py` | (신규) | 연결 실패·시간 초과·5xx만 재시도하고 취소·4xx·응답 파싱 실패는 그대로 돌려주는 공통 GET helper를 둔다 |
| `src/heymoa/infrastructure/server/context_source.py` | 모든 GET을 한 번만 시도하고 실패를 `ContextUnavailableError`로 좁힌다 | 공통 helper로 읽은 뒤 기존 오류 변환과 전사 비노출 규칙을 유지한다 |
| `src/heymoa/infrastructure/server/knowledge_request.py` | 프로젝트 지식·그래프 GET을 한 번만 시도한다 | 같은 helper를 사용하되 기존 `KnowledgeReadFailure` 분류와 계약 검증은 바꾸지 않는다 |
| `src/heymoa/infrastructure/agent/chatbot/runner.py`, `src/heymoa/infrastructure/container/lanes.py` | 컨텍스트·프로젝트 지식 어댑터에 retry 정책이 없다 | 적재한 정책을 읽기 어댑터에만 주입한다 |
| `src/heymoa/infrastructure/agent/chatbot/context/retrievers/scoped.py`, `src/heymoa/infrastructure/rendering/notes.py` | 목록 실패나 선택 노트 하나의 실패가 모델 호출 전 컨텍스트 전체를 끝낸다 | 목록 실패와 노트별 실패를 명시적인 unavailable 블록으로 렌더하고 읽힌 자료는 유지한다 |
| `src/heymoa/infrastructure/tools/notes.py` | 권한 목록 또는 노트 본문 조회 실패가 도구 밖으로 전파된다 | 제한 retry 소진 뒤 해당 도구만 실패 결과로 접고 Agent 턴은 계속한다. 권한 목록을 못 읽으면 본문을 조회하지 않는다 |
| `src/heymoa/application/identifiers/ordinals.py`, `src/heymoa/application/services/chat_references.py` | 번호만 역해석하고 손상된 관계·근거 checkpoint 값이 턴을 끝낼 수 있다 | 등록 항목과 정확히 일치하는 구형 TSID 별칭을 찾는 비변경 조회와 항목별 checkpoint 복구를 제공한다 |
| `src/heymoa/infrastructure/tools/project_knowledge.py`, `src/heymoa/infrastructure/tools/knowledge_graph.py` | 구형 대화가 다시 낸 TSID를 번호표 밖 참조로 거절한다 | N·P·K·R·E 표에 이미 등록된 정확한 대상만 호환하고 다른 표·임의 TSID는 외부 조회 전에 거절한다 |
| 관련 `tests/unit/**` | 부분 반영 차단, 단발 GET, 전체 컨텍스트 실패를 현재 동작으로 고정한다 | 정상 결과 보존, retry 분류·소진, 회의 무중단, checkpoint 항목 격리, 모든 번호표의 TSID 비노출·왕복을 회귀 테스트한다 |

## 순서

### 1. 부분 반영 전사의 분석 준비 허용

- 바꾸는 것: `meeting_readiness.py`에서 반영 사실과 AI 시도의 동일 run·동일 구간 대조는 유지하되, `AttemptStatus.PROCESSED`와 짝이 맞는 `PARTIAL_RECORDED`를 전사 coverage에 포함한다. `REJECTED_*`, `IN_PROGRESS`, `ABANDONED`, `STALE`의 비복구 구간과 종료 경계 gap은 성공 집합에 넣지 않는다.
- 검증: `uv run pytest -m 'not eval' tests/unit/application/meeting_analysis/test_readiness.py tests/unit/application/meeting_analysis/test_generation.py tests/integration/test_meeting_source_binding.py`
- 판정: 부분 반영만 있는 완전·일관·종료 전사는 준비 성공이고, 거절·포기·진행 중·구간 누락·원본 불일치는 모델 호출 전에 기존 실패 코드로 끝난다. 어떤 fixture에서도 회의·feed·lane 상태 변경 port를 호출하지 않는다.
- 되돌리기: 이 커밋만 revert하면 부분 반영을 다시 후속 `APPLIED`가 필요한 구간으로 판정한다. 데이터 변경은 없다.

### 2. 회의 분석 모델 복구와 선택적 하위 실패 격리

- 바꾸는 것: `meeting_analysis.py`와 `meeting-analysis.yml`에 회의 모델 호출의 시도 상한과 backoff를 두고 `meeting.py`가 시간 초과·연결 실패·provider 408/409/429/5xx만 구조화 출력 파싱 전에 다시 호출한다. SDK의 숨은 retry는 계속 0으로 두며 인증·권한·잔액·허용 모델·moderation·알 수 없는 예외와 파싱·스키마·입력 한도 실패는 반복하지 않는다. 그 뒤 `meeting_relations_generation.py`가 기본 회의 관계를 먼저 만든 뒤 담당/기한과 프로젝트 대상 수집·프로젝트 대비를 서로 독립적으로 시도한다. 재시도까지 소진된 담당/기한 실패는 미정 담당/기한으로, 프로젝트 단계 실패는 빈 프로젝트 관계·변경으로 축소하고 원인 타입과 run을 로그로 남긴다. `meeting_generation.py`는 보존된 관계 그래프로 `RELATIONS` 성공과 `SUMMARY` 실행을 계속한다. 기본 회의 관계 생성 자체가 없거나 출력 검증이 실패한 경우만 기존 영역 실패를 유지한다.
- 검증: `uv run pytest -m 'not eval' tests/unit/infrastructure/agent/meeting_analysis/test_meeting_model.py tests/unit/infrastructure/policies/test_manifest.py tests/unit/application/meeting_analysis/test_generation.py tests/unit/application/meeting_analysis/test_project_relation_screening.py tests/unit/application/meeting_analysis/test_summary_result.py tests/integration/test_meeting_execution.py`
- 판정: 첫 모델 호출에 시간 초과·연결·provider 일시 실패를 주입하면 YAML 예산 안에서 성공 결과를 복구하고, 같은 실패가 소진되면 선택 호출만 격리한다. 인증·계약·파싱 실패는 한 번만 호출한다. 담당/기한 실패를 소진시키면 회의 관계와 미정 담당/기한이 남고, 프로젝트 지식 조회·대비 실패를 주입하면 회의 관계와 생성된 담당/기한이 callback 결과에 남으며 평가·요약이 실행된다. 기본 관계 모델의 결정적 잘못된 출력은 재시도하지 않고 `RELATIONS`와 그 관계 그래프에 의존하는 요약만 실패한다.
- 되돌리기: 이 커밋만 revert하면 프로젝트 대비 실패가 다시 `RELATIONS`와 그 위의 요약을 실패시킨다. 외부 저장값과 계약은 바뀌지 않는다.

### 3. YAML 기반 App Server 읽기 retry와 Agent 자료 격리

- 바꾸는 것: `runtime.py`·`heymoa.yml`·`loading.py`에 App Server 읽기 retry 정책을 추가하고, 신규 `server/read_retry.py`를 `context_source.py`와 `knowledge_request.py`가 공유한다. `runner.py`·`lanes.py`는 같은 정책을 주입한다. `scoped.py`·`notes.py`·`rendering/notes.py`는 목록 실패, 선택 노트별 실패, 도구의 권한 확인/본문 실패를 각각 unavailable 결과로 축소한다.
- 검증: `uv run pytest -m 'not eval' tests/unit/infrastructure/policies/test_manifest.py tests/unit/infrastructure/server/test_context_source.py tests/unit/infrastructure/server/test_project_knowledge.py tests/unit/infrastructure/server/test_knowledge_graph.py tests/unit/infrastructure/agent/chatbot/test_retrievers.py tests/unit/infrastructure/tools/test_scope_boundary.py tests/unit/infrastructure/test_container.py`
- 판정: 연결 실패·시간 초과·5xx는 YAML 예산만큼 backoff 후 성공하거나 기존 도메인 실패로 끝난다. 4xx·잘못된 봉투·스키마·참조 실패는 한 번만 호출한다. workspace 목록 실패 때 노트 본문을 조회하지 않고도 Agent가 unavailable 컨텍스트로 응답하며, 선택 노트 하나 실패는 다른 노트·프로젝트 자료를 지우지 않는다. 취소는 sleep이나 retry에 삼켜지지 않는다.
- 되돌리기: 이 커밋만 revert하면 모든 읽기가 다시 단발 호출과 전체 컨텍스트 실패로 돌아간다. callback·실시간 write 경로에는 영향이 없다.

### 4. 번호표 checkpoint 복구와 제한된 구형 TSID 호환

- 바꾸는 것: `ordinals.py`에 표를 변경하지 않는 exact-match 조회를 두고 `chat_references.py`가 TSID 형식과 N·P·K·R·E별 identity를 중앙에서 대조한다. `merge_state`는 목록 모양과 각 항목의 TSID·revision을 따로 검증한다. 노트·프로젝트 지식·그래프 도구와 tool target은 중앙 resolver를 사용한다. 새 렌더와 도구 결과는 계속 번호만 낸다.
- 검증: `uv run pytest -m 'not eval' tests/unit/application/identifiers/test_ordinals.py tests/unit/application/chatbot/test_chat_references.py tests/unit/infrastructure/tools/test_scope_boundary.py tests/unit/infrastructure/tools/test_project_knowledge.py tests/unit/infrastructure/tools/test_knowledge_graph.py tests/unit/infrastructure/rendering/test_notes.py tests/unit/infrastructure/rendering/test_project_knowledge.py tests/unit/infrastructure/rendering/test_knowledge_graph.py tests/unit/infrastructure/rendering/test_transcripts.py tests/unit/infrastructure/agent/live/test_output.py tests/unit/infrastructure/agent/meeting_analysis/test_meeting_model.py tests/unit/infrastructure/agent/project_analysis/test_model.py`
- 판정: 현재 표에 등록된 같은 TSID만 구형 인자로 해석되고 임의 TSID·다른 표 접두사·범위 밖 번호는 외부 요청 전에 거절된다. 관계·근거·항목 checkpoint에 잘못된 값이 섞여도 그 값만 제외된다. 실시간·회의 분석·프로젝트 분석·Agent의 모델 입력에는 원본 TSID가 없고 렌더 번호는 같은 id·revision으로 왕복한다.
- 되돌리기: 이 커밋만 revert하면 구형 TSID 도구 인자는 다시 거절되고 손상 checkpoint가 턴을 끝낼 수 있다. 번호 부여 순서와 저장 스키마는 바꾸지 않는다.

## 마지막 관문

각 단계의 focused test와 사용자 diff 검토가 끝난 뒤 APP 브랜치 HEAD에서 레지스트리 검증 전문 `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`을 한 번 통째로 적용한다. 이 레포에서는 과금 eval 실행 방지를 위해 마지막 명령을 `uv run pytest -m 'not eval'`로 실행하고, 별도로 `uv run ruff format --check .`도 통과시킨다. 그 뒤 callback·SSE 계약 대조와 AI-only diff를 다시 확인한다.

운영 검증은 AI 배포 뒤 기존 수동 분석 요청으로 `0RMA37K4SKRZT`와 다른 부분 반영 종료 회의 한 건을 재요청한다. 각 영역의 terminal 결과, 모델 호출 발생, retry 시도 수와 최종 오류, Agent의 `message_end` 도달을 확인한다. 자동 요청·server 저장 정책이 범위 밖이므로 수동 재요청 성공을 자동 복구 완료로 확대 해석하지 않는다.

## 안 하는 것

- heymoa-server의 자동 분석 요청 조건, callback 검증·검토 가능 정책, watchdog과 저장 스키마를 바꾸지 않는다.
- heymoa-web의 실패·재시도 화면과 부분 반영 안내를 바꾸지 않는다.
- 부분 반영 구간을 재처리하는 lane이나 과거 결과 backfill을 만들지 않는다.
- 회의 종료·중지·재개, 전사 저장, 실시간 feed 중지, lane 차단을 호출하거나 상태를 바꾸지 않는다.
- callback, 분석 전체 재실행, 인증·권한·4xx·계약·스키마·참조 오류와 결정적 모델 출력에는 자동 retry를 추가하지 않는다.
- 범용 HTTP retry 프레임워크나 새 의존성을 도입하지 않는다. 이번 AI → App Server GET 경계의 작은 helper만 둔다.
- 새 프롬프트, 모델 변경, 관계 어휘, DB 마이그레이션, 외부 API 계약 변경을 포함하지 않는다.
