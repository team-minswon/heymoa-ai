# 프로젝트 비교·개념 요약과 승인 지식 읽기 — 구현 순서

- 이슈: [APP-461](https://linear.app/minswon/issue/APP-461)
- spec: docs `origin/docs/app-461/project-analysis:projects/PRO-34-회의-결과-확정과-프로젝트-연결/spec/APP-461/spec.md` @ `fd30f0c`
- 프로젝트 브랜치: `pro-34/meeting-results-project-links` ← `dev`
- APP 브랜치: `feat/app-461/project-analysis` ← `pro-34/meeting-results-project-links`
- 병합: APP → PRO는 squash, PRO → dev는 rebase. 사용자 승인된 기존 PRO-34 브랜치 이름을 유지한다.
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`
- 코드 기준: PRO `0f4d215b`, 재사용할 APP-463 PR #151 `ca43ea6`. APP-463이 PRO에 병합된 뒤 이 계획 브랜치를 PRO로 rebase하고 구현한다.

## spec 검토 결과

| 관점 | 물은 것 | 확인한 결과 |
|---|---|---|
| 계약 | 기존 명제·분석 계약으로 표현 가능한가 | 기존 Proposal은 승인항목·업무 상태를 갖지 않는다. APP-462 owner spec `461583b`의 APPROVED/REVIEW 참조와 버전·목록/상세 경계를 사용한다. 내용 보강은 서버 owner `81b9043`에서 동의했다. 새 AI 요청·callback은 구현 뒤 AI 소유 계약에 반영한다. |
| 실측 | 실제 품질이나 비용으로 제시한 수치가 있는가 | 없다. 합성 fixture로 효과·참조·실패 분리를 증명하고 실제 회의 정확도는 주장하지 않는다. 모델 호출 한도는 기존 정책 계층에 두고 측정 전 수치를 성능 보장으로 쓰지 않는다. |
| 경계 | 재사용 코드와 실제 호출자를 확인했는가 | APP-463의 MeetingInput/ReviewSnapshot·readiness·PgSingleFlight·HTTP callback 정책·모델 registry·PromptSource를 확인했다. MeetingRun은 note와 복수 영역에 묶여 있어 프로젝트 요청을 가짜 회의로 만들지 않는다. 새 단일 목적 실행을 별도 port와 저장 형식으로 둔다. |
| 되돌리기 | 저장 후 되돌리기는 어떻게 하는가 | 새 endpoint·agent 도구 호출을 중지하면 기존 분석·대화는 유지된다. AI 실행 테이블은 재전달 기록이며 승인 정본을 쓰지 않는다. server의 실제 승인 복구는 별도 명시적 승인이다. |
| 열린 질문 | 착수를 막는 결정이 남았는가 | 담당·기한 원문 문자열, 업무 상태, 독립 비교/요약, 검토본 분리, owner 읽기 경로·페이지는 확정됐다. 실제 server 생성 계약과 왕복 검증은 후속 연결 관문이며 초기 DTO·모델·보관 구현을 가짜 API 성공으로 보고하지 않는다. |

## 건드리는 것

경로는 `src/heymoa/` 기준이다. 안쪽은 우리 명제·근거·효과 어휘를 쓰고 HTTP/모델/DB 형식은 어댑터가 번역한다.

| 파일 | 현재 | 변경 |
|---|---|---|
| `application/dto/project_analysis/input.py` | 신규 | 프로젝트 설명·실제 설명 revision·승인 버전, 승인항목·관계·원본 근거와 읽기 완전성. 비교에만 MeetingInput을 함께 받는다. |
| `application/dto/project_analysis/comparison.py` | 신규 | 신규 승인 의도와 기존 승인항목의 명시적 변경, 관계 설명·적용 조건·불확실성·효과별 근거. |
| `application/dto/project_analysis/summary.py` | 신규 | 목적·범위·핵심 개념·현재 방향·쟁점의 설명과 원본 출처, 요약 불가 사유. |
| `domain/value_objects/project_relation.py` | 신규 | AI 관계 어휘의 방향·허용 kind와 생성 당시 label·정의 버전. 저장 소비자는 열린 문자열을 받는다. |
| `application/services/project_references.py` | 신규 | 모델 번호의 APPROVED/REVIEW·근거 복원과 결과 의미 검증. |
| `application/interfaces/project_analysis.py` | 신규 | 생성·실행 보관·callback에 필요한 좁은 port. |
| `application/dto/project_analysis/job.py`, `run.py` | 신규 | 단일 목적 요청과 고정 입력, 접수·실행·종결·소유권 규칙. |
| `application/services/project_generation.py`, `project_execution.py` | 신규 | 목적별 준비·생성·검증, 기존 lock 안의 접수·중단 종결·보관 결과 재전달. |
| `infrastructure/agent/analysis/project.py`, `project_output.py`, `project_summary_output.py` | 신규 | 기존 모델·프롬프트·관측 경계에 두 생성 호출을 연결한다. 서로 독립인 비교 효과와 요약 출처의 구조화 출력 번역을 나눠 둔다. |
| `infrastructure/rendering/project.py` | 신규 | 설명·승인본·검토본의 출처 종류와 번호, 모델에 실제 제공한 범위. |
| `application/policies/project_analysis.py`, `infrastructure/policies/project-analysis.yml` | 신규 | 모델 호출·입력 예산의 배포 정책. |
| `infrastructure/policies/loading.py`, `heymoa.yml`, `prompts.yml` | 기존 정책 조립 | 독립 비교/요약 호출 등록과 기동 검사. |
| `infrastructure/persistence/project_analysis.py`, `project_archive.py`, 다음 migration | 신규 | 프로젝트 AI 실행 테이블 하나와 버전 있는 내부 보관 형식. |
| `presentation/schemas/project_analysis.py`, `project_input.py` | 신규 | 목적을 구분하는 요청과 상태 응답, 원본 사실의 입력 변환. |
| `infrastructure/server/schemas/project_callback.py`, `project_results.py`, `project_result_archive.py`, `project_notifier.py` | 신규 | 종결 결과 변환과 단일 callback 전달. |
| `presentation/api/v1/project_analyses.py`, 라우트·Services·dependencies·container 조립 | 기존 조립에 추가 | 별도 POST와 BackgroundTasks 연결. 기존 분석 서비스는 재작성하지 않는다. |
| `application/interfaces/project_knowledge.py`, `application/dto/project_knowledge.py`, `application/dto/knowledge_summary.py` | 신규 | 범위·페이지·항목 상세·요약을 읽는 port와 원본 값. |
| `infrastructure/server/project_knowledge.py`, `schemas/project_knowledge.py`, `schemas/knowledge_summary.py` | 신규 | APP-462 제공자 호출·봉투 번역·권한/충돌/조회 실패 분류. |
| `infrastructure/tools/project_knowledge.py`, `tools/catalog.py`, `tools/__init__.py`, container 도구 조립 | 신규/기존 | 승인항목 목록·상세·개념 요약 읽기 도구와 주입. |
| `infrastructure/rendering/project_knowledge.py` | 신규 | 승인 여부·현재성·버전·방향·근거와 페이지 위치를 보존하는 도구 결과. |
| 대응 `tests/unit/`, `tests/integration/`, `tests/fixtures/project_analysis/` | 신규 | 합성 관계/효과·요약·페이지·재전달 fixture 및 실제 PG/HTTP 경계. |

## 순서

### 1. 승인본·검토본 입력과 결과 값

- 원장 ProposalReference와 승인항목 참조를 분리한다. REVIEW는 APP-463의 검토 항목을 사용하며 비교 결과의 APPROVED 참조는 같은 입력의 승인항목 revision만 가리킨다.
- 입력에는 현재 유효 여부와 실제 근거를 남긴다. 현재 비교·요약에 과거 항목을 끼워 넣지 않고, 빈 승인본과 불완전 조회를 구분한다. 설명의 null은 정상 원본 값이다.
- 효과는 신규 승인 의도와 기존 항목 변경을 구분한다. 기존 항목은 기대 revision과 내용·현재 유효성·업무 상태·담당 원문·기한 원문의 값 변경 또는 근거 추가를 가진다. 미변경은 명시적 효과 없음이며 null 해제와 다르다. 내용은 null/빈 값 불가다.
- 대체·공존·충돌·보강·완료·취소·재언급은 AI 의미 판정이다. 서버에 관계 이름으로 상태를 계산시키지 않는다. 재언급은 근거 추가만 허용하고 동일 검토 항목을 새 업무와 기존 업무 재언급으로 동시에 생성하지 않는다.
- 검증: `uv run pytest -q tests/unit/application/project_analysis tests/unit/domain/test_project_relation.py` 및 변경 파일 mypy. 효과가 원장 CLOSED를 사용하지 않는지, 외부 참조·옛 revision·담당/날짜 추정·누락과 해제 구분을 확인한다.
- 되돌리기: 안쪽 값과 검증만의 독립 커밋이다. 새 호출 경로는 아직 없다.

### 2. 독립 비교·요약 생성

- 먼저 application 준비·검증과 가짜 generator를 연결하고, 다음 커밋에서 모델 어댑터·렌더·정책을 연결한다. 새 LangChain API를 쓰게 되면 공식 문서를 확인한다.
- 비교는 완전한 현재 승인본과 준비된 원본·검토본을 사용한다. 설명만의 요약은 회의·화자 준비와 무관하다. 요약 실패가 비교 성공을 바꾸지 않는다.
- 모델 출력은 입력 번호로만 참조한다. 바깥 어댑터가 번호를 복원하고 application이 실제 입력의 참조·kind·효과·근거를 검증한다. 문장 유사성만으로 재언급·완료를 확정하지 않는다.
- 예산 초과는 입력을 임의 절단하지 않고 실패다. 원본/승인 버전과 대상 수·호출 결과는 서비스 관측과 기존 Langfuse 경계를 사용한다. 유료 품질 평가는 실행하지 않는다.
- 검증: 대응 단위 검사와 `tests/unit/infrastructure/agent/project_analysis`. 첫 프로젝트, 대체/공존/충돌, 단순 재언급, 설명 근거만 있는 요약, 없는 이름·상대 날짜 비합성, 생성 실패 분리를 확인한다.
- 되돌리기: 새 모델 호출 등록만 제거하면 기존 모델 경로가 유지된다.

### 3. 단일 목적 실행 보관과 재전달

- 비교와 개념 요약은 각자의 요청 ID·AI 실행 ID·입력 버전을 가진다. 요청은 목적을 하나만 지정하며 다른 목적의 결과를 retained 영역으로 엮지 않는다.
- 기존 PgSingleFlight와 짧은 저장 트랜잭션을 사용한다. 최초 접수, 시작 소유권, 종결 보관의 규칙은 안쪽 run 값이 담당한다. 모델·HTTP는 DB 트랜잭션 밖이다.
- 접수 기록을 먼저 보관한다. 같은 요청/같은 입력은 같은 실행이고 다른 내용은 충돌이다. lock 없는 미완료 RUNNING은 중단 실패로 종결한다. 같은 실행에서 몰래 재생성하지 않고 새 요청이 이전 실행을 참조한다.
- 관계 이름·표시·정의 버전과 실제 입력을 내부 JSON에 보관한다. HTTP DTO를 저장 포맷으로 쓰지 않고 token을 저장하지 않는다. 현재 enum으로 과거 보관 결과를 재검증하지 않는다.
- 검증: `tests/integration/test_project_analysis_runs.py`, `test_project_execution.py`. 중복 접수·동시 생성·프로세스 중단·보관 실패·오래된 소유권·입력 변경과 재전달을 PG에서 확인한다.
- 되돌리기: 새 경로 호출을 끄고 기록은 보존한다. 새 범용 workflow/outbox는 없다.

#### 실행 저장 질의와 검증 예산

예산은 운영 실측이 아닌 로컬 PG 검증 목표다. 10,000개 실행의 식별자 조회 계획을 확인하고,
요청/결과 본문은 동일 요청 재전달 fixture로 별도 검증한다. 전역 목록·폴링 질의는 없다.

| 호출 | 질의 | 빈도·예산 |
|---|---|---|
| 접수 | request_id 충돌 없는 INSERT 후 동일 request_id 단건 조회 | POST마다, 기존 실행 10,000개에서 1초 이내 |
| 복원·이전 실행 확인 | run_id 단건 조회 | 접수/실행 및 재생성에만, 1초 이내 |
| 시작·결과·중단 저장 | run_id 단건 FOR UPDATE와 갱신 | 각 상태 전이마다, 모델/HTTP는 트랜잭션 밖 |

request_id PK와 run_id UNIQUE만 사용한다. 프로젝트·시간·상태 인덱스는 사용 질의가 없어 만들지 않는다.

### 4. 접수·callback 계약과 조립

- 새 `POST /internal/v1/project-analyses`에서 비교/개념 요약 목적을 받는다. 요청·원본 오류는 접수 전, 접수 후 준비·생성 오류는 같은 실행의 종결 결과로 관측한다.
- 접수/진행 202, 종결 200에서도 보관 callback을 재전달한다. 충돌 409, 접수/복원 저장 실패 503이다. requestId를 callback 경로와 연결하고 신뢰된 origin·정확한 경로만 허용한다. 204만 ACK이며 redirect를 따르지 않는다.
- server의 현재 요약/승인본 적용 판정은 요청에 고정한 실제 설명 revision·승인 버전·검토본 revision의 저장 CAS다. AI inputVersion으로 server CAS를 대체하지 않는다.
- 검증: 새 DTO/route/notifier 관련 검사, 기존 meeting/analysis 경로 회귀, 실제 PG+MockTransport 왕복. 코드에서 얻은 schema를 AI 소유 계약에 반영해 server에 checkpoint를 전달한다.
- 되돌리기: 새 라우트·조립만 제거할 수 있다. 기존 회의 분석과 채팅 계약은 유지된다.

### 5. 승인 지식 읽기 도구

- 별도 ProjectKnowledge port를 ToolDeps에 주입한다. 기존 ContextSource의 노트 조회와 인증 문제 전체를 고치지 않는다. workspace/requestedBy는 AgentContext.turn에서 얻으며 모델 인자로 신뢰하지 않는다. 선택 프로젝트 범위를 자동으로 넓히지 않는다.
- APP-462의 실제 owner 경로를 호출한다. 목록·상세는 최초 승인 버전을 후속 호출에 유지하고, 관계/근거의 독립 페이지 및 null 생략을 보존한다. 잘못된 after ID·권한 거절·409·조회 실패를 정상 빈 응답으로 바꾸지 않는다.
- agent가 순서 있는 목록에서 항목을 선택하고, 상세에서 근거와 직접 연결을 확인한다. server에 의미 검색을 요구하거나 새 벡터/그래프 저장소를 만들지 않는다.
- 출력의 첫머리에 승인 버전·이력 여부·페이지 위치를 둔다. 출력 예산으로 항목을 줄일 때 실제 반환한 마지막 ID에서 이어 읽을 수 있게 하고, 잘림 뒤의 마지막 원본 ID로 건너뛰지 않는다. 단일 항목이 예산을 넘으면 명시적으로 한계를 반환한다.
- 검증: owner 계약에서 만든 독립 fixture, 페이지 충돌·다른 프로젝트·생략/빈 봉투·긴 항목·관계 방향·요약 오래됨, 도구 runtime→port→HTTP까지 관련 검사. 새 도구 노출은 실제 provider 연결 뒤 한다.

### 6. 독립 검증과 실제 소비자 연결

- tester가 실패·경계 검사와 불필요한 중복 검사를 확인한다. 전체 검사와 기존 pair는 최종 단계에서 실행하고 커밋마다 반복하지 않는다.
- APP-460/462와 실제 요청→비교/요약→callback 저장, 승인→다음 회의 비교, agent 페이지 읽기를 검증한다. APP-464는 표시·근거 이동·저장 충돌·갱신을 검증한다. fixture만으로 실제 통합 완료를 주장하지 않는다.
- artifact와 PR에 코드로 증명한 것, 합성 모델의 한계, 실제 통합 실행 여부를 구분해 남긴다.

## 마지막 관문

`uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

이어 `uv run pytest -m "pair and not eval"`와 신규 server 왕복을 수행한다. 이미지/제공자가 없으면 미실행을 통과로 처리하지 않는다. 여러 파일·계약을 바꾸므로 code-review 프로토콜에 따른 교차 전체 리뷰를 수행한다. APP → PRO 통합 이후 모든 PRO-34 소비자를 연결해 dev로 반영한다.

## 안 하는 것

새 범용 workflow·worker·outbox·벡터 DB·GraphRAG, server 의미 검증기, AI 자동 승인, 계정 ID 추정·날짜 정규화·알림·보드, 다른 프로젝트 자동 탐색, 기존 ContextSource 전체 리팩터는 추가하지 않는다. 실제 품질 수치를 검증 없이 완료 기준으로 만들지 않는다.

## 지식 조회 연결 checkpoint

- 제공자: server `e292fc4f`, owner 생성 계약 `a62eaa4`. 세 GET은 읽기 전용이며 최신 요약 요청과 마지막 성공을 분리한다.
- AI `431de879`: 목록·상세·요약 도구를 읽기 포트에 연결했다. 요청자·workspace는 runtime만 사용하고 선택 프로젝트 외 탐색은 거절한다. 항목 단위 예산 조정으로 실제 표시한 마지막 ID를 유지한다.
- 모델이 회의록 없는 프로젝트도 선택할 수 있도록 기존 `context/retrievers/scoped.py`에 선택 프로젝트 ID를 명시했다. 노트 조회 규칙·권한 구현은 변경하지 않았다.
- server PG HTTP export의 원문과 해시를 `tests/fixtures/project_knowledge/exchanges.json`에 보존했다. 파일별 scope·독립 페이지·과거 관계·최신 실패와 과거 성공 요약의 소비를 검증했다. 이는 응답 교환이며 실모델 품질 또는 승인 통합 완료가 아니다.
- 독립 tester 189개와 최종 전체 검사 2,955개가 통과했다. 기존 server pair와 교차 리뷰는 진행 중이다. 프로젝트 비교/요약 생성 callback의 실제 server 저장, 전체 승인과 다음 회의 비교 연결은 남아 있다.

## 관측 경계 보강

현재 프로젝트 실행은 모델 호출 외의 저장·복원·callback 시간과 준비 실패의 결과 지표가 없다.
`application/dto/project_analysis/report.py`의 단계 보고를 `ProjectExecution`이 생성하고,
`infrastructure/observability/project_analysis.py`가 기존 observer 방식으로 집계한다.
container가 observer callback을 주입하고 시간 함수도 교체 가능하게 둔다.
성공·실패·취소를 나누며 반환된 준비/생성 실패 코드도 실패로 집계한다.
실행 ID는 로그에만 두고 지표 라벨에는 넣지 않는다. 관측 실패가 결과 보관·전달을 깨지 않는다.
관련 서비스·observer 검증과 기존 실제 PG 실행 회귀를 수행한다.

## 분석 잠금의 연결 풀 예산

서로 다른 실행 둘이 2개짜리 PG 풀을 잠금으로 점유하면 각 상태 조회가 timeout으로 실패함을 재현했다.
`LimitedSingleFlight`가 잠금 연결을 얻기 전에 실행 자리를 확보하며, 회의·프로젝트 분석은 container에서 같은 인스턴스를 받는다.
`DatabasePolicy.analysis_pool_share`로 이 두 경로의 합산 점유를 제한한다(기본 3분의 1).
연결 한 개뿐인 설정은 기동에서 거절한다. 기존 live/채팅의 전체 자원 예산을 보장하는 변경은 아니다.
자리가 없으면 SingleFlight의 기존 False 경로로 접수 상태를 유지한다. 새 worker나 숨은 재생성을 만들지 않으며
동일 POST 재요청을 받으면 실행을 다시 시도한다. server의 자동 재요청/watchdog 연결은 APP-460/462 후속이며 아직 미완료다. 취소·예외·잠금 실패에서도 실행 자리를 반납한다.
2개 풀의 다중 요청, 포화 중 재접수, 자리 반환 뒤 같은 요청 실행, 동일 요청의 멱등 callback을 PG로 검증한다.

## 지식 조회 관측

기존 도구 시간은 승인 버전 충돌·응답 오류를 개별 조회 결과로 구분하지 않는다.
`infrastructure/observability/project_knowledge.py`에서 기존 임베딩의 wrapper→observer 방식을 적용한다.
container가 ProjectKnowledge port를 감싸 목록·상세·요약의 성공/실패/취소, 실패 코드, 시간을 기록한다.
HTTP 성공 후 참조/버전 번역까지 성공한 경우만 조회 성공이다. 관측 실패는 반환값이나 원래 오류를 바꾸지 않는다.
본문·자격 증명·ID를 지표에 싣지 않는다. 실제 HTTP 대역으로 오류 분류와 취소를 검증한다.

## 도구 실행 맥락의 직렬화 경계

실제 직결 ToolNode에서 합성 단기 토큰이 Pydantic의 mappingproxy 직렬화 경고에 포함됨을 재현했다.
인프라 AgentContext의 credentials를 Pydantic 직렬화에서 제외한다. 도구는 같은 런타임 객체로 토큰을 읽으며 값의 불변성도 유지한다.
경고를 전역으로 숨기거나 domain에 직렬화 의존을 넣지 않는다. 실제 도구 graph의 경고·입력 직렬화 제외와 토큰 전달을 함께 검증한다.

### 요청 의존성 조회 비용과 DB 연결 예산

사용자 지시에 따라 서비스 조립을 유지하면서 요청마다 단순 속성 조회를 thread pool로 보내는 비용과 프로세스별 DB 풀 합산을 점검한다.

1. `presentation/dependencies.py`의 Services 및 서비스 조회 함수를 async로 전환한다. 기존 주입 그래프와 서비스 수명은 유지한다. 관련 route 검사와 동일 ASGI 비교로 thread pool 전환 제거를 확인한다.
2. SQLAlchemy와 checkpoint 풀의 생성 위치·공유 범위·실제 설정을 확인한다. 연결 수는 배포 인스턴스·교체 중 중첩·App Server 및 관리 연결까지 고려할 검토 자료이며, 임의의 합산 상한으로 정책 로딩을 거절하거나 기본 풀을 축소하지 않는다. 실제 DB 최대 연결과 배포 설정을 확인하지 않고 전역 안전을 주장하지 않는다.

사용자 정정에 따라 합산 예산 필드·강제 검증·기본 풀 축소를 되돌린다. 일반 풀의 기존 최대는 5+10, checkpoint는 설치 라이브러리 기본 최대 4로 프로세스당 합산 19다. App Server는 외부 override가 없으면 Hikari 최대 10이며 실제 복제본 수와 같은 DB 인스턴스 사용 여부는 미확인이다. 이 수치는 진단 기준이며 운영 적정값으로 확정하지 않는다. 풀 재사용·취소 후 반납·종료와 일반 트랜잭션/checkpoint 자동커밋을 실제 PG로 검증한다. 하네스에는 생성·종료 소유권과 설정/점유/대기의 확인 경로를 검토하도록 남긴다.

### DB 환경설정과 적용값 확인

사용자 승인에 따라 풀 크기·대여 대기·checkpoint keepalive/TCP timeout을 기존 DatabaseSettings로 이동한다. 일반 풀 5+10, checkpoint 최소/최대 4, 대기 30초와 기존 네트워크 기본값을 유지한다. DatabasePolicy에는 배분 비율만 남기고 container가 최종 환경설정의 capacity를 실시간/분석 조립에 전달한다. 합산 예산 검증은 추가하지 않는다. engine/checkpoint factory, 조립, 두 YAML, .env.example 및 기존 테스트 호출부를 함께 수정한다. 기동 로그는 URL/자격 증명 없이 허용한 설정 필드만 기록한다. 환경변수→실제 풀 및 동시 실행 제한의 연결, PG 수명/트랜잭션, 관련 route를 검증하며 전체 테스트는 매 커밋 반복하지 않는다.

### 승인 지식 조회의 HTTP 장애 분류

503 text 응답이 `HttpProjectKnowledge.read_items`에서 INVALID_RESPONSE로 분류되는 것을 실제 HTTP 대역으로 재현했다. 기존 실시간 read_success와 같은 순서로 5xx는 본문 파싱 전에 UNAVAILABLE로 분류한다. 성공 200의 잘못된 본문은 INVALID_RESPONSE, 인증 401/403과 계약상 404/409 분류는 유지한다. 자동 재시도·새 worker·정상 빈 응답은 추가하지 않는다. project_knowledge.py의 상태 분기와 중복 503 코드 표를 정리하고 기존 adapter/observer/도구 테스트로 목록·상세·요약의 전달과 오류 라벨을 검증한다.

### 승인항목 수정 뒤 비교 입력 교환

APP-462의 실제 revision 쓰기와 Capture 저장에서 내보낸 수정 전/후 요청을 `tests/fixtures/project_analysis/revision_comparison_exchange/`에 바이트 그대로 보관한다. 전체 승인 API가 아닌 저장 단위 교환이며 상위 fixture의 approvalVersion 증가를 구분한다. 기존 ready 비교 fixture의 준비 진행 설정은 입력 경로를 주입받아 재사용한다. 새 `test_revision_project_comparison_exchange.py`에서 동일 회의/변경 승인 판·항목 revision/과거 관계 제외를 실제 모델 입력에서 대조하고, 두 실행의 inputVersion 분리·callback 참조·각 요청 재전달을 실제 AI HTTP+PG로 확인한다. 모델은 합성이며 원본 본문·식별자·입력 버전을 임의로 수정하지 않는다. callback/receipt를 서버에 돌려주고 수신 확인은 별도 기록한다.
### Graph Retriever와 읽기 이벤트 — APP-565 로 이관

목록·상세 도구를 넘는 다단계 탐색과 프로젝트 간 연결·정제 제안은 APP-565(AI)·APP-563(서버 계약)에서 진행한다.
근거 spec은 docs/app-461/project-analysis `13d3206`의 「Agentic RAG의 그래프 읽기」 절이다.

### 액션 아이템 문맥 읽기 — 어댑터만 남기고 판단 lane 보류

APP-462 checkpoint(서버 `3ff3d063`, docs `f81648e`)의 `GET …/review-items/{itemId}/action-context` 소비 어댑터
(`infrastructure/server/action_context.py`)와 export 원문(`tests/fixtures/action_context/`)만 남긴다.
소비자는 당분간 없다. 담당·기한·내용을 축으로 갈라 제안하던 `ACTION_ITEM_UPDATE` lane 은 서버와 합의해
보류했고 `parked/app-461/action-item-proposal` 브랜치에 보관한다. 검토 항목의 담당·기한은 사람이 검토 화면에서
입력하고, AI 채움이 필요해지면 새 목적 대신 비교 결과 additions 의 `assigneeText`/`dueText`(이미 callback 에 있음)를
서버가 읽는다.
