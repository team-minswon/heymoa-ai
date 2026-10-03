# 명제 기반 회의 맥락 보강 — 구현 순서

- 이슈: [APP-463](https://linear.app/minswon/issue/APP-463)
- spec: docs `origin/docs/app-463/meeting-context-enrichment:projects/PRO-34-회의-결과-확정과-프로젝트-연결/spec/APP-463/spec.md` @ `b6215cb`
- 프로젝트 브랜치: `pro-34/meeting-results-project-links` ← `dev`
- APP 브랜치: `feat/app-463/meeting-context-enrichment` ← `pro-34/meeting-results-project-links`
- 병합: APP → PRO는 squash, PRO → dev는 rebase. 각 단계의 검증과 사용자 diff 검토를 거친다.
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`
- 코드 기준: `origin/dev @ 0f4d215bcfd9caf8a10530b0b091272d7db641a6`

사용자가 파일 배치·원본 push·별도 접수/callback·AI 실행 기록 테이블 하나와 병합 대상을 확인했다. server pane의 원본 읽기 시점·중단 복구 검토도 반영했다. 식별자는 영어만 쓴다는 레포 규칙에 따라 프로젝트 브랜치도 영어로 정한다.

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 기존 `CreateAnalysisRequest`·`SucceededCallback`은 새 부분 결과를 표현하지 못한다. 구형 DTO에 영역 이름을 끼워 넣지 않고 새 요청·결과 경계를 추가한다. `ProposalHeadBody`는 RESOLVED를 QUESTION에만 허용하므로 CLOSED ISSUE 예시를 spec에서 수정했다. 새로운 QUESTION 관계는 만들지 않는다. |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 기존 분석 평가 사례 JSON 여섯 파일을 열어 구조와 전사를 확인했다. 명제 revision·관계 정답은 없어 새 기능의 정확도 기준으로 쓰지 않는다. 점수·정확도·토큰 상한을 임의로 확정하지 않으며 합성 계약 fixture와 실제 품질 평가를 구분한다. |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 확인했나 | 접수는 `analyses.py`의 BackgroundTasks, 조립은 `container/lanes.py`·`container/__init__.py`, 웹 연결은 `main.py`·`Services`·`dependencies.py`다. `PgAnalysisArchive`는 구형 MeetingItem만 읽고 잘못된 보관분을 None으로 바꾸므로 새 결과를 그대로 넣을 수 없다. `LiveProgressRepository`와 `LiveRuns`에서 진행·반영 결과를 읽을 수 있지만 전체 과거 attempt 조회는 추가해야 한다. |
| 되돌리기 | 복구 비용은 얼마인가 | 구형 분석 코드와 테이블을 유지하고 새 경로 호출을 중지할 수 있게 한다. AI 재전달용 실행 기록만 추가하며 승인 정본을 쓰지 않는다. 새 테이블을 즉시 삭제하지 않고 코드 롤백 뒤 기록을 보존한다. |
| 사람에게 물은 것 | 무엇이 결정됐고 무엇이 남았나 | 점수 없는 세 평가 축, AI → server → web 전환, 영역별 실패, PRO-45 소유권과 최소 구현, 아래 파일 배치·새 요청 경로·실행 기록 저장 방식은 사용자 확인을 받았다. 실제 품질 표본·긴 회의 비용은 구현 검증 과제로 남고, 품질 달성으로 보고하지 않는다. |

**구현 방식 제안.** 처음에는 App Server가 회의 전체 원본과 버전·종료·화자 상태를 새 요청에 싣는 방식을 사용한다. 모델용 선별·번호맵·해시는 싣지 않는다. AI가 자기 진행 기록과 기존 `LiveRuns.recover_run`의 반영 결과를 대조하고 모델 입력을 만든다. 이를 위해 새 App Server 조회 API나 별도의 분석 폴링 worker를 이번 이슈에서 만들지 않는다. APP-460은 원본을 일관되게 공급하고 새 callback을 저장하는 소비자 구현을 맡는다.

**원본과 반영 사실의 같은 읽기.** 요청에는 원본 전체와 같은 DB 읽기 시점에 관측한 run별 반영 사실(식별자·전사 구간·저장 결과), 명제 revision, 종료 경계·전사·화자 버전과 조회 완전성을 함께 싣는다. APP-460의 원본 공급은 일관된 DB snapshot에서 이 사실을 읽어야 한다. 서로 다른 시점의 조회를 합친 payload에는 완전한 입력이라는 보장을 붙이지 않는다. 이는 모델용 해시나 의미 계산이 아니라 저장 사실을 원본과 함께 읽는 책임이다.

**기존 저장 사실의 한계.** server dev `5a707584`의 `DiarizationJob`, `MapSpeakersToSegmentsHandler`, 전사·화자 저장 모델에는 명시적 전사/화자 revision과 화자 처리가 대상으로 읽은 전사 버전이 없다. 이를 기존 필드로 가정하거나 완료 상태·행 수정 시각·임의 숫자로 대신하지 않는다. AI 입력은 이 사실의 부재를 표현하고, 비어 있지 않은 회의에서 버전 또는 화자 처리 대상 버전을 확인하지 못하면 준비 성공을 반환하지 않는다. APP-460이 제공할 최소 저장 출처 정보의 실제 필드·수집 시점은 server spec에서 구체화하고 통합 검증한다. 이는 저장 사실을 기록·제공하는 범위이며 준비 여부·모델 입력 해시는 AI가 계속 판단한다. 정상 빈 회의는 전사/화자 처리 대상이 없어 별도로 판정한다.

AI 준비 판단의 기준은 **요청 원본과 함께 읽힌 반영 사실**이다. `recover_run`은 이후 결과 대조와 진단에만 쓰고, status/failure만으로 옛 payload의 명제 포함 여부를 증명하지 않는다. 원본에 포함된 사실에서 미완료·부분 반영인 run이 나중에 APPLIED가 되어도 같은 payload로 분석하지 않는다. 새 원본이 필요하다는 결과를 반환하고 App Server가 다시 읽어 새 요청 식별자로 보낸다. 후속 성공으로 실패 구간을 복구했다고 판정하려면 그 성공과 새 revision이 요청의 같은 읽기에 포함되어야 한다. 원본과 반영 사실을 묶는 정보가 누락된 요청도 준비 성공으로 읽지 않는다.

요청 운반 후보는 새 `POST /internal/v1/meeting-analyses`다. 최초 접수·진행 중은 202, 동일 요청의 종결 상태 조회는 200으로 구분한다. 구형 `/analyses`의 선택 필드를 계속 늘리는 방식보다 구형 종료 분석의 fallback·멱등 처리에 미치는 변경이 적다. callback도 새 결과 형식을 받는 별도 경계를 APP-460과 연결하며, 기존 callback에 새 결과를 보내지 않는다. 정확한 wire 필드와 callback 경로는 이 제안의 승인 후 코드와 계약 fixture에서 구체화한다.

핵심 안쪽 호출 모양은 다음과 같다. 모델이 반환한 구조를 그대로 신뢰하지 않고 결과를 검증한 뒤 보관·전달한다.

```python
class MeetingGenerator(Protocol):
    async def generate_region(
        self, inputs: MeetingInput, region: AnalysisRegion, run_id: Tsid
    ) -> RelationResult | EvaluationResult: ...

class MeetingReadiness(Protocol):
    async def find_failure(self, inputs: MeetingInput) -> RegionFailure | None: ...

# 생성 서비스는 위 두 port와 result_version_factory를 주입받습니다.
# 준비 판단은 원본과 같은 읽기의 반영 사실만 소비합니다.
# 영역 결과를 application에서 검증한 뒤 반환해 다음 생성 전에 보관할 기회를 줍니다.
# 실행 lock·보관·재전달 조립은 3b에서 연결합니다.
```

## 건드리는 것

경로는 `src/heymoa/` 기준이다. 신규 파일은 사용되는 타입과 함수만 공개한다. 표는 파일 배치 제안이며 사용처 없는 기반 클래스·플러그인 등록 구조는 추가하지 않는다.

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `domain/value_objects/meeting_relation.py` | 신규 | 이번 회의 관계의 방향·허용 유형과 판단 상태. 기존 `ProposalKind`를 사용한다. |
| `application/dto/meeting_analysis/input.py` | 신규 | 회의 전체 원본 참조·revision·종료 사유·화자 정보·읽은 버전과 고정된 실행 입력. 모델용 번호는 원본 필드에 넣지 않는다. |
| `application/dto/meeting_analysis/result.py` | 신규 | 맥락·관계 결과와 평가 결과, 요청 영역·성공·실패·평가 불가의 구분. 결과 없음과 요청하지 않음을 구별한다. |
| `application/dto/meeting_analysis/job.py` | 신규 | 호출자 요청 식별자, AI 실행 식별자, 입력 버전, 요청 영역과 신뢰된 callback 대상. 새 생성과 재전달을 구별한다. |
| `application/interfaces/meeting_analysis.py` | 신규 | 모델 호출·실행 기록·진행 사실 조회·결과 전달의 필요한 port 메서드. 이번 서비스가 실제 부르는 것만 둔다. |
| `application/services/meeting_readiness.py`, `application/services/meeting_generation.py` | 신규 | 원본·진행 이력의 준비 판정과 요청 영역 생성. 결과 검증은 application에서 한 번 수행하며 영역 실패를 값으로 남기고 취소는 전파한다. 보관·전달 제어는 3b에서 연결한다. |
| `application/services/meeting_references.py` | 신규 | 모델 번호의 원본 ID 복원, 참조·revision·관계 유형 검증, 기존 관계 중복 제거. 검증 규칙은 notifier에 복사하지 않는다. |
| `infrastructure/agent/analysis/meeting.py` | 신규 | `ModelRegistry`·`PromptSource`를 사용하는 관계·평가 생성 어댑터. 두 영역의 실패를 각각 반환하는 고정된 실행 흐름. |
| `infrastructure/agent/analysis/meeting_output.py` | 신규 | 관계·평가 구조화 출력 스키마. 기존 `SectionItems`와 섞지 않는다. |
| `infrastructure/rendering/meeting.py` | 신규 | 같은 원본을 두 호출이 읽도록 렌더한다. 원본 참조 ↔ 모델용 번호의 일회성 표를 만든다. |
| `application/policies/meeting_analysis.py`, `infrastructure/policies/meeting-analysis.yml` | 신규 | 관계·평가 호출에 필요한 정책만 둔다. 기존 `NodeSpec`·모델 등록·timeout 규약을 사용한다. |
| `infrastructure/policies/loading.py`, `heymoa.yml`, `prompts.yml` | 기존 정책·프롬프트 로딩 | 새 호출 두 자리와 프롬프트를 등록하고 기동 시 capability 검사에 포함한다. 기존 섹션의 지시는 바꾸지 않는다. |
| `infrastructure/persistence/meeting_analysis.py` | 신규 | AI 요청·실행·고정 입력·영역별 결과를 저장하고 동일 결과를 재전달한다. 구형 `analysis_results`를 재해석하지 않는다. |
| `infrastructure/persistence/live/meeting_progress_dao.py` | 신규 | 기존 AI 진행·attempt 이력의 사실을 읽는다. 서버 반영 결과는 원본과 같은 읽기의 사실로만 대조하며 이후 `LiveRuns` 조회로 이전 입력을 승격하지 않는다. |
| `migrations/versions/`의 다음 revision | 신규 | AI 실행 기록 테이블 하나. 입력·결과 보관을 위한 테이블이며 별도 outbox는 만들지 않는다. revision 번호는 구현 때 현재 head 다음으로 정한다. |
| `infrastructure/server/meeting_notifier.py`, `infrastructure/server/schemas/meeting_callback.py` | 신규 | 새 결과의 wire 변환·HTTP 전달. `CallbackTarget`, 기존 HTTP client와 내부 token 처리를 재사용한다. |
| `presentation/schemas/meeting_analysis.py`, `presentation/api/v1/meeting_analyses.py` | 신규 | 새 원본 요청과 202 접수. 요청 자체의 오류·신뢰하지 않는 callback은 접수 전에 거절한다. |
| `presentation/api/__init__.py`, `dependencies.py`, `services.py`, `main.py`, `infrastructure/container/lanes.py`, `container/__init__.py` | 라우트·DI·앱 연결 | 새 서비스만 연결한다. 기존 분석·채팅·실시간 서비스의 역할은 바꾸지 않는다. |
| `tests/fixtures/meeting_analysis/`, `tests/unit/`의 대응 위치, `tests/integration/` | 신규 검증 | 전체 입력·부분 실패·재전달·참조 오류 fixture와 실제 저장 경계 검증. |

**재사용의 한계.** `PgSingleFlight`·HTTP client·정책 로더·모델 registry·prompt source·기존 식별자/명제 enum은 재사용한다. `AnalysisResult`·`SectionItems`·`PgAnalysisArchive`는 구형 요약 항목·오류 처리와 묶여 있어 새 결과를 억지로 끼워 넣지 않는다. 실시간 `Proposal`은 종료 사유를 안 담으므로 원본 분석 DTO를 closed 값만으로 만들지 않는다. 새 분석의 안전한 보관 순서를 구형 분석의 대규모 리팩터로 확대하지 않는다.

## 순서

```mermaid
flowchart LR
    A["1. 입력·결과와 참조 규칙"] --> B["2. 준비 판단과 생성"]
    B --> C["3. 실행 기록·재전달"]
    C --> D["4. 요청·callback·DI"]
    D --> E["5. 독립 검증·계약 인계"]
```

### 1. 원본 입력과 결과 경계

- 바꾸는 것: DTO, 관계 값 객체, 참조 복원 함수와 합성 fixture. 원본 명제의 ID·내용을 결과 생성으로 교체하지 않는다. 입력에 없는 참조는 실패로 나타낸다.
- 검증: `uv run pytest -m "not eval" tests/unit/application/meeting_analysis tests/unit/domain/test_meeting_relation.py` 및 `uv run mypy`. 해결된 QUESTION 보존·RETRACTED 제외·원본 ISSUE 상태 유지·관계 없는 명제 보존·유효하지 않은 revision을 확인한다.
- 되돌리기: 이 커밋만 revert 가능. 서비스 진입점과 저장 변경은 아직 없다.

### 2. 준비 판단과 두 영역 생성

- 검토 단위: 2a는 준비 판단·기존 AI 진행 이력 조회와 그 검증, 2b는 관계·평가 모델 호출·출력 검증·렌더·정책 연결로 나눈다. 각 단위를 커밋하고 사용자 diff 확인 뒤 다음으로 간다. 아래 기능 범위와 책임은 그대로 유지한다.
- 2a 파일: `application/dto/meeting_analysis/progress.py`, `application/interfaces/meeting_analysis.py`, `application/services/meeting_readiness.py`, `infrastructure/persistence/live/meeting_progress_dao.py`와 대응 테스트. 저장 사실은 원본과 같은 읽기에 포함된 반영 순서로 소비한다. 서버 기록에 없는 포기 구간은 복구 순서를 증명할 수 없으므로 성공으로 추정하지 않는다.
- 2b 배치: 준비 판단 파일의 크기를 유지하기 위해 영역별 생성 순서는 `application/services/meeting_generation.py`에 둔다. 호출은 기존 LangChain `call_linked`·구조화 출력 경로를 재사용하며 새 그래프나 worker는 만들지 않는다. 관계 결과를 먼저 반환해 보관할 기회를 준 뒤 평가를 진행한다. 각 영역은 한 번만 호출하고 SDK 재시도는 끈다. 실패 영역의 재생성은 새 실행 요청으로 추적한다.
- 2b 정책: 기존 분석 모델·55초 실패 경계를 초기값으로 사용한다. 렌더된 전체 입력의 임시 수용 한도는 200,000자이며 자르지 않고 초과 실패로 반환한다. 모델 토큰 용량이나 실제 긴 회의 품질을 보장하는 수치가 아니다.
- 2a 검증: `uv run pytest -m "not eval" tests/unit/application/meeting_analysis tests/integration/test_meeting_analysis_progress.py`, `uv run mypy`, `uv run lint-imports --cache-dir .cache/import-linter`. 모델 호출 0회에 대한 실제 생성 경계 검증은 2b에서 수행한다.
- 바꾸는 것: application 서비스·원본 진행 조회 어댑터·모델 출력 스키마·렌더·프롬프트·정책. 모델 호출 경계에는 기존 LangGraph/모델 호출 패턴을 활용하며 범용 실행기와 동적 노드 등록 체계를 만들지 않는다. 실제 LangGraph API를 추가할 때 공식 문서와 설치 버전을 확인한다.
- 준비 판정: cursor와 PROCESSED를 전량 성공으로 읽지 않는다. 해당 구간의 실제 APPLIED/PARTIAL_RECORDED/거절 결과, 미해결·포기 시도를 대조한다. 후속 성공으로 복구된 구간은 과거 실패만으로 영구 차단하지 않는다. 결과 조회 실패는 준비 실패이며 정상 빈 회의가 아니다. 판정은 AI application에 둔다.
- 입력 시점 검증: T1 원본에는 마지막 명제가 없고 T2에 apply가 끝나 T3의 recover_run만 APPLIED인 fixture는 새 원본 필요로 끝난다. 모델 호출은 0회다. T2 반영과 새 명제 revision을 함께 읽은 새 요청에서만 준비 성공을 허용한다. 요청의 반영 사실 누락·불완전 조회·화자 버전 불일치도 같은 경계에서 검증한다.
- 검증: `uv run pytest -m "not eval" tests/unit/application/meeting_analysis tests/unit/infrastructure/agent/meeting_analysis` 및 `uv run lint-imports --cache-dir .cache/import-linter`. 모델 대역으로 평가만 실패·관계만 실패·출력 파싱 실패·근거 없는 인과·정상 빈 결과·평가 불가·취소를 확인한다. 입력 예산을 넘으면 전체 회의인 척 잘라 호출하지 않는다.
- 되돌리기: 이 커밋 revert 가능. 생성 기능은 아직 외부 요청에 연결하지 않는다.

### 2c. 명제 종류별 추가 관계와 공통 전달 형식

- 사용자 확인: 안건 소속, 현황 보고의 진행 대상, 인사이트의 판단 근거를 PRO-34에 추가한다. 의미·상태 경계는 spec의 종류별 표를 따른다.
- 바꾸는 것: `MeetingRelationKind`에 `BELONGS_TO`(안건 이외→안건), `REPORTS_PROGRESS`(현황 보고→결정·실행 항목·이슈), `SUPPORTS_DECISION`(인사이트→결정)을 더한다. 기존 출력 스키마는 이 enum을 그대로 사용하고 모델 호출은 늘리지 않는다.
- 사용자 추가 결정: AI 관계 정의(표시 이름·정의 버전·허용 끝점)를 한 표에 선언하고 공통 검증을 사용한다. AI 내부 생성 어휘는 제한하되 server 전달 kind는 열린 문자열로 둔다. 의미를 변경하면 정의 버전을 올리고 과거 결과의 이름·버전을 보존한다.
- 배치 추가: `infrastructure/server/schemas/meeting_relation.py`에 끝점·revision·kind 문자열·표시 이름·정의 버전·판단·근거를 옮기는 공통 전달 초안을 둔다. 기존 callback에는 연결하지 않는다. 서버의 실제 수용 계약은 APP-460 통합 전 확정한다.
- 기능 증명: 합성 모델 출력의 관계를 실제 참조 검증·공통 직렬화에 통과시킨다. 같은 전달 스키마가 AI enum에 없는 미래 kind도 보존하는지 확인한다. 이는 서버 저장 통합이나 모델 의미 정확도 검증이 아니다.
- 기존에 없는 안건 소속을 원본 사실로 취급하지 않도록 `MeetingProposal.agenda`와 렌더 필드를 제거한다. 소속은 결과 관계로만 제안한다. 질문 출처인 `resolves`는 보존하고 revision 조회가 공급해야 할 사실로 구분한다.
- 검증: 종류 조합 전체에서 허용 방향을 검사한다. 모델 출력→원본 참조 복원, 철회 끝점 거절, 해결된 질문 소속, 근거 없는 제안 거절, 원본 내용·상태 불변을 확인한다. 관계·평가 프롬프트와 합성 fixture를 보완하며 실제 품질 측정으로 보고하지 않는다.
- 명령: `uv run pytest -q -m 'not eval' tests/unit/domain/test_meeting_relation.py tests/unit/application/meeting_analysis tests/unit/infrastructure/agent/meeting_analysis`, `uv run mypy`, `uv run lint-imports`와 변경 파일 ruff 검사.
- 되돌리기: 이 단계만 revert 가능하다. 새 관계의 server 저장·web 표시는 APP-460/462/464의 후속 통합 범위이며 아직 연결하지 않는다.

### 3. 실행 기록과 동일 결과 재전달

- 검토 단위: 3a는 실행 기록 DTO·저장 port·보관 직렬화·Postgres·migration·실제 DB 검증, 3b는 기존 lock과 생성 서비스의 접수·중단 복구·재전달 제어 연결이다. 저장 경계를 먼저 독립 검토한다.
- 아키텍처 검토 후속: 준비 판정은 `MeetingReadiness` port와 `meeting_readiness.py`의 `MeetingReadinessCheck.find_failure`로 명시하고 결과 버전 발급 callable을 생성 서비스에 주입한다. 모델 어댑터는 파싱·번호 복원까지만 수행하고 결과 판정은 application 한곳에서 한다. 저장 port의 중복·실패·멱등 약속과 중단의 `expected_owner`를 명시한다.
- 보관/전송 분리: 관계 표시 이름·정의 버전을 관계 결과 생성 시 고정한다. 저장기는 server schema를 사용하지 않는 버전 명시 내부 형식으로 보관한다. 기존 보관 본문은 재조회 시 그대로 유지하고 전송 변환은 후속 notifier가 맡는다. 새 DB·범용 Repository를 추가하지 않는다.
- 사용자 검토 반영: 실행 시작·영역 보관·중단·동일 요청 규칙은 `MeetingRun`이 담당한다. Postgres 어댑터는 잠근 행을 복원하고 이 규칙을 호출한 뒤 저장한다. 별도 DB에서도 같은 규칙을 쓰며 SQL 없는 단위 테스트로 검증한다. 스키마·port 메서드·업무 동작은 유지한다.
- 3b 배치: `application/services/meeting_execution.py`에 접수·lock 아래 재확인·보관 후 전달을 둔다. `application/interfaces/meeting_analysis.py`에 영역 스트림과 종결 전달 port를 추가한다. `job.py`에 외부 요청과 이전 성공 영역의 참조, `run.py`에 회의·프로젝트와 보존 참조를 표현한다. 기존 snapshot에 참조를 함께 보관하며 새 테이블·컬럼은 추가하지 않는다. 입력 버전과 실행 식별자 발급은 주입하고 HTTP·container 연결은 4에서 한다.
- 3b 재생성: 이전 실행은 같은 회의·프로젝트의 종결 실행이어야 한다. 동일 입력에서 미요청 성공 영역의 실행·결과 버전을 직접 참조하며 연속 재생성에도 이 참조를 유지한다. 입력이 다르면 모든 영역을 요청하고 기존 성공을 재사용하지 않는다.
- 3a 배치: `application/dto/meeting_analysis/run.py`, `application/interfaces/meeting_runs.py`, `infrastructure/persistence/meeting_analysis.py`, `infrastructure/persistence/meeting_archive.py`, migration 0014, `tests/integration/test_meeting_analysis_runs.py`. 보관 본문은 생성 시 확정한 표시 이름·정의 버전을 포함하고 읽을 때 현재 AI enum으로 재해석하지 않는다.
- 저장 질의: 최초 요청은 request_id 충돌 없는 INSERT 후 동일 요청 조회, run_id 단건 조회, 실행 시작과 영역 보관·중단은 해당 행만 잠그는 짧은 트랜잭션이다. 모델·HTTP 호출은 트랜잭션 밖이다. request_id 기본 키와 run_id 고유 제약 외 인덱스는 추가하지 않는다. 원본은 재현용 기록이며 원본 조회 API로 제공하지 않는다. callback 토큰은 보관·동일 요청 비교에서 제외한다.
- 검증 규모/예산: 로컬 합성 1,000행에서 run_id 단건 조회의 EXPLAIN과 1초 이내 완료를 확인한다. 운영 규모나 성능 보장이 아닌 초기 회귀 기준이다. 접수/재전달 요청 때만 조회하며 폴링 질의는 만들지 않는다.


- 바꾸는 것: 실행 기록 port·Postgres 어댑터·추가 migration·application 처리 순서. 최초 요청을 기록하고 AI 실행 식별자를 발급한다. 요청 중복은 같은 실행을 찾으며 다른 입력을 감지할 책임은 AI에 둔다. 새 입력·영역 재생성 요청은 새 AI 실행을 만든다.
- 결과는 callback 전에 보관한다. 성공 영역을 먼저 보관해 다른 영역의 실패로 잃지 않으며, 완성한 실행 결과는 수정하지 않는다. 저장 실패 때 결과를 보냈다고 처리하지 않는다. 실행 기록은 접수됨·실행 중·종결을 구분한다. 실행 중 표시는 실행 lock을 가진 서비스가 모델 호출 전에 저장한다.
- 동일 요청이 다시 오면 같은 실행을 조회한다. 아직 접수 상태라면 동일 실행을 BackgroundTasks에 다시 예약할 수 있지만 lock 안에서 시작 여부를 다시 확인해 중복 생성하지 않는다. lock이 잡혀 있으면 202로 진행 중을 반환한다. 다른 실행자가 lock을 획득했는데 기록이 실행 중이면 이전 실행의 중단으로 판정한다. 경과 시간만으로 살아 있는 실행을 중단시키지 않는다.
- 중단된 실행은 보관한 성공 영역을 유지하고 나머지 요청 영역을 중단 오류로 종결·보관한다. 종결 보관 후 200 응답과 재전달할 callback에 실행 중단, 기존 성공 영역의 결과 버전, 재생성이 필요한 영역을 명시한다. 생성하지 않은 영역을 성공 빈 결과로 채우지 않는다. 종결 보관 실패는 5xx로 노출하며 중단 처리가 끝났다고 응답하지 않는다. lock 소유권을 잃은 실행자의 후발 쓰기도 종결 기록을 바꾸지 못하도록 조건부 저장한다.
- 새 생성 요청은 새 요청 식별자와 이전 실행 참조, 대상 영역을 갖고 AI가 새 실행 식별자를 부여한다. 원본 버전이 같을 때만 이전 성공 영역의 결과 버전을 참조할 수 있다. 새 실행이 요청하지 않은 영역을 삭제하거나 이전 실행의 결과를 덮지 않는다. 입력 버전이 바뀌면 이전 성공 결과도 현재 입력의 성공으로 재사용하지 않고 새 입력 기준의 필요한 영역 전체를 요청한다.
- 검증: `uv run pytest -m "not eval" tests/integration/test_meeting_analysis_runs.py tests/integration/test_meeting_execution.py tests/unit/application/meeting_analysis`. 실제 DB로 ACK 유실·중복 요청·동일 식별자의 다른 입력·부분 결과 보관·보관 오류·프로세스 재진입을 확인한다. 누락된 보관분과 손상된 보관분을 구별한다.
- 되돌리기: 새 경로 호출을 중단하고 코드 revert. 기존 테이블은 바꾸지 않으며 새 실행 기록은 보존한다.

### 4. 접수·callback과 앱 연결

- 검토 단위: 4a는 요청·응답·callback wire와 보관 결과의 HTTP 전달, 4b는 route·오류 응답·BackgroundTasks·DI 연결이다. 전송 계약을 먼저 독립 검증하고 앱 조립을 다음 커밋에서 검토한다.
- 4a 배치: `presentation/schemas/meeting_input.py`는 원본 wire와 안쪽 입력 변환, `meeting_analysis.py`는 요청과 접수 상태 응답이다. `infrastructure/server/schemas/meeting_results.py`는 영역 결과와 보관 형식 변환, `meeting_callback.py`는 종결 callback이다. `infrastructure/server/meeting_notifier.py`는 단일 HTTP 전달만 맡는다. 두 경계의 대응 단위 테스트를 추가한다.
- 식별자·전달: 요청은 `requestId`, `previousRunId`, `requestedRegions`, `callbackUrl`, `inputs`를 받는다. AI `runId`·`inputVersion`은 응답과 callback에만 있다. callback 경로는 `/internal/v1/callbacks/meeting-analyses/{requestId}`이며 요청 식별자로 접수와 연결한다. 영역 결과는 `region`, `status`, 성공의 `resultVersion`·`result` 또는 실패의 `error`로 구분한다. `retainedResults`는 이번에 생성하지 않은 과거 성공의 영역·실행·결과 버전 참조이며 결과 삭제를 뜻하지 않는다.
- 상태 응답은 본문 없이 요청 영역 각각의 PENDING/SUCCEEDED/FAILED와 성공 버전·실패 코드를 나타낸다. callback은 모든 요청 영역이 종결됐을 때만 보낸다. 저장 내부 `format_version`은 전송하지 않으며 버전 없는 기존 보관분과 버전 1을 명시적으로 변환한다. 알 수 없거나 손상된 보관 형식은 HTTP 발송 전에 실패하고 재생성으로 우회하지 않는다.

- 바꾸는 것: 새 요청·202·callback DTO와 route, notifier, DI. 기존 BackgroundTasks 접수 방식과 `PgSingleFlight`를 사용한다. 새 queue·worker는 만들지 않는다. 접수한 요청과 실행 기록으로 다시 진입할 수 있게 한다.
- 새 callback은 요청한 모든 영역의 종료 상태를 함께 전달한다. 요청하지 않은 영역의 부재는 허용하되 요청했는데 빠진 결과는 오류다. 평가 재생성 요청은 관계 결과의 삭제를 뜻하지 않는다. server의 승인 CAS는 구현하지 않는다.
- 접수 이후 준비 미완료·새 원본 필요·반영 결과 조회 실패도 실행 실패로 보관하고 callback을 시도한다. 같은 요청을 재전송하면 동일 실패와 후속 행동을 200 응답에서 확인한다. 같은 실패 요청을 재전송하는 것만으로 새 생성은 시작하지 않는다. 결과 보관을 읽을 수 없으면 5xx이며 재생성으로 우회하지 않는다.
- APP-460은 요청 식별자와 반환된 AI 실행 식별자로 callback 대기를 기록한다. 응답/ACK 유실이나 callback 대기 만료 시 기존 재요청 정책의 timeout·backoff를 적용해 동일 POST를 재전송한다. 진행 중 202는 대기 연장, 종결 200은 상태 저장과 보관 결과 재전달로 처리한다. 중단·재시도 가능한 조회 실패에는 정책 한도 안에서 새 요청 식별자로 필요한 영역을 요청하고, 새 원본 필요에는 원본을 다시 읽은 뒤 새 요청을 보낸다. 재시도 한도에 도달하거나 입력 계약을 위반하면 실패를 보존하고 자동 반복하지 않는다. 이 요청 관리 책임은 App Server이고 AI 쪽 polling worker는 만들지 않는다.
- 계약 fixture: 관계 성공만 보관한 뒤 프로세스를 종료하고 동일 POST를 보내면 중단 상태·성공 관계 버전·평가 재생성 필요가 관측된다. 새 요청으로 평가만 생성하면 관계 모델은 다시 호출하지 않는다. 준비 미완료·조회 실패·callback 유실도 동일 POST로 상태를 복구하며, 202 이후 영구 무응답으로 남지 않는다. 실제 App Server의 대기·재요청 정책 연결은 APP-460에서 통합 검증한다.
- 검증: `uv run pytest -m "not eval" tests/unit/presentation/meeting_analysis tests/unit/infrastructure/server/test_meeting_notifier.py tests/unit/presentation/analysis tests/integration/test_analyses_idempotency.py`. 구형 요청·callback 회귀, 202 이전 검증, 모델 호출 이전 준비 실패, 신뢰하지 않는 callback, token 보존·비노출, 새 wire 실제 직렬화를 확인한다.
- 되돌리기: 새 경로 호출 중단. 구형 분석 요청과 보관분은 유지된다.

### 5. 독립 검증과 소비자 인계

- APP-460 소비자 계약 보완: 불변 전사의 실제 화자 처리 대상 `speakerSourceSegmentIds`를 선택적 nullable 입력으로 받는다. `SourceRead`와 wire 변환에만 추가하고 AI readiness가 전체 ID 집합을 대조한다. 중복은 입력 오류, 누락·외부 대상은 새 원본 필요다. 기존 nullable revision 검증은 목록이 없을 때 유지하며 모순된 두 증거는 거절한다. `meeting_archive`는 새 값이 null이면 필드를 생략해 기존 입력 digest·snapshot을 그대로 유지한다. 숫자 revision을 새로 만들거나 server에 모델 입력 해시를 요구하지 않는다. 실제 mappingResult 저장·현재 raw 매핑과의 소속 확인은 APP-460이 맡는다. 대상 추가 경합·빈 대상/null·중복·기존 digest 재전달을 관련 fixture로 검증한다.
- 바꾸는 것: tester가 실패·경계 검증을 보완하고 결과 표를 작성한다. 원본 ISSUE 해결 제안·RESOLVED QUESTION 보존·RETRACTED 제외·정상 빈 회의·부분 반영·후속 복구를 포함한다.
- 기존 여섯 분석 사례는 전사 탐색 자료로만 사용한다. 명제·관계 정답을 별도로 검토한 사례로 품질 검증을 설계하며, 합성 fixture 통과를 실제 회의 품질 확보로 보고하지 않는다. 유료 eval은 이번 계획 작성이나 단위 검증에서 실행하지 않는다.
- 검증: 다음 마지막 관문. APP-460 소비자가 아직 없으면 새 계약의 fixture 검증과 실제 server 저장 통합 미실행을 구분한다. 사용자에게 기능을 열기 전에는 APP-460·462·464 연결 검증이 필요하다.
- 되돌리기: 검증·문서만의 변경은 revert 가능. 구현 결과가 spec과 다르면 spec을 먼저 수정한다.

## 마지막 관문

### 소비자 연결 보완: 사람 검토본

APP-460 `d9de03b`와 APP-462 `19af842`의 별도 검토 항목 결정을 대조했다. 현재 `MeetingInput.proposals`와 결과의 `ProposalReference`만으로는 사람 추가 항목을 표현하지 못한다. 기존 원본 배열을 검토 내용으로 덮으면 readiness와 원본 출처가 잘못되므로 다음 단위로 보완한다. 새 테이블이나 workflow는 필요 없다.

1. `application/dto/meeting_analysis/review.py`에 검토 항목 참조·내용·포함 여부·선택적 원본 출처·검토본을 둔다. `input.py`는 선택적인 검토본을 보관하고 원본 참조·전사 근거·중복을 검사한다. `result.py`는 원본 또는 검토 참조를 받는다. 검토 참조는 별도 타입이며 같은 숫자 ID라도 원본과 같다고 취급하지 않는다. 기존 원본 생성자의 기본값과 동작은 유지한다.
2. `application/services/meeting_references.py`와 `infrastructure/rendering/meeting.py`는 검토본이 있으면 포함된 검토 항목의 번호·revision·내용을 사용한다. 원본은 선택 출처와 이력으로 구분한다. readiness는 원본만 확인한다. 제외된 항목·편집 전 원본으로 나온 결과는 실패시키며 원본 없는 검토 항목도 가짜 출처 없이 처리한다. 빈 전사에 검토 항목이 있으면 정상 빈 회의 결과로 숨기지 않는다.
3. `presentation/schemas/meeting_input.py`는 기존 `inputs` 원본 구조에 선택적 `reviewSnapshot`을 더한다. 검토 입력은 같은 파일의 원본 참조·근거 타입을 재사용하며 별도 모듈의 순환 의존을 만들지 않는다. sourceSnapshot은 이 원본 필드 묶음의 개념 이름이며 기존 요청 필드를 일괄 변경하지 않는다. `meeting_relation.py`·`meeting_results.py`는 기존 proposalId/revision 결과와 새 type=REVIEW/itemId/revision 결과를 구분해 보낸다. APPROVED 참조는 APP-461의 프로젝트 비교에서만 받는다.
4. `meeting_archive.py`는 검토본이 없으면 새 필드를 생략해 기존 digest·snapshot을 유지하고 검토본이 있으면 전체 내용을 보관한다. 결과는 검토 참조 종류를 함께 보관한다. 보관된 기존 결과는 이전 형식 그대로 재전달한다. 실제 구현 스키마에서 AI 소유 계약을 갱신하고 소비자에게 checkpoint를 전달한다.

검증은 원본 ID와 검토 ID 충돌, 사람 추가·편집·제외, 오래된 항목 revision, 외부 원본/전사 참조, 검토본 변경의 새 입력 버전, 기존 digest 및 callback 보존을 관련 단위·PG 경로로 수행한다. 각 커밋마다 전체 테스트를 반복하지 않고 마지막 보완 완료 뒤 최종 검사를 수행한다. 새 server 저장 통합은 APP-460의 요청·callback 연결 뒤 실행한다.

APP-460 `785468d9`의 실제 completionOrder와 legacy null을 대조했다. `SourceRead`·`meeting_input.py`에 기본 true인 `applyOrderKnown`을 추가하고 `_source_failure`가 false를 SOURCE_BINDING_UNAVAILABLE로 반환한다. `meeting_archive.py`는 기본 true를 생략해 기존 digest를 유지한다. false 입력에서 진행 조회·모델 호출 없이 실패를 보관하는 경계와 기존 digest를 관련 검사로 확인한다. 이 필드는 같은 읽기의 저장 순서 출처 존재 사실이며 서버에 후속 복구의 의미 판정을 맡기지 않는다.

구현 단계별 사용자 diff 확인 뒤 독립 tester와 전체 검사를 수행한다.

`uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

계약에 영향을 주므로 `uv run pytest -m "pair and not eval"`를 실행한다. server 이미지가 없으면 통과나 skip으로 보고하지 않는다. 새 소비자의 실제 저장·승인 동작은 APP-460·462 구현 뒤 별도로 검증하며 기존 pair 통과로 대체하지 않는다. 피어 리뷰는 repo code-review 프로토콜의 호출 조건과 종료 조건을 따른다.

내부 경계를 코드·fixture로 구체화한 뒤 AI 소유 계약을 docs에 반영해 server spec의 입력으로 넘긴다. 현재 공유 계약과 PRD가 이미 새 기능을 담는다고 가정하지 않는다. 실제 품질 측정과 긴 회의 비용에 답이 없는 동안 성능·정확도 달성 주장은 하지 않는다.

## 안 하는 것

- App Server의 모델 입력 구성·해시 검사·의미 role 검증, 다른 프로젝트 명제 조회, 사용자 승인·화면 구현.
- 기존 apply의 같은 runKey 첫 결과 반환 규칙 변경, QUESTION 외 RESOLVED 허용, ISSUE 상태를 AI 제안만으로 닫기.
- 범용 workflow·별도 outbox·새 메시지 브로커·다른 기능을 위한 추상화, 실시간 classifier·임베딩·인출 체계 재작성.
- 기존 분석 전체 리팩터, unrelated 코드·docstring·포맷 정리, 임의 품질 수치와 새 모델 선택.
