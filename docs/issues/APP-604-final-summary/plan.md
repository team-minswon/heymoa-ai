# 회의 뒤 요약과 관계 판정 이관 순서

- 이슈: [APP-604](https://linear.app/minswon/issue/APP-604)
- spec: docs `origin/docs/app-604/final-summary:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-604/spec.md` @ `56f353e`
- 프로젝트 브랜치: `pro-48/명제-관계-온톨로지-재정립` ← `dev`
- APP 브랜치: `feat/app-604/final-summary` ← `origin/pro-48/명제-관계-온톨로지-재정립`
- 병합: APP → PRO PR을 열어 독립 리뷰한 뒤 squash한다. PRO → dev PR은 프로젝트 통합 단계에서 다룬다. 구현 단계마다 세션이 diff를 직접 검토하고 다음 단계로 간다. APP-1151 실서버 짝 검증은 병합 전에 통과해야 한다.
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 발행한 약속과 어긋나나 | AI 계약 `3570618`에서 abstract·SUMMARY agendaLinks·conflicts·약한 meetingLinks·priorNotes previous와 현재/이전 명제의 선택 taskStatus 및 확정 관계 선택을 확인했다. 옛 칸은 deprecated로 유지한다. server의 수기 계약은 바꾸지 않고 APP-1151이 생성·미러한다 |
| 실측 | 실제로 잰 구성인가 | 인계 문서의 T1 v16b·T2 b3t·T3 nC·T4 f와 입력·정답·manifest·결과를 열었다. 사용자의 후속 지시에 따라 바뀐 구성은 제품 코드로 비교 실험하고 가장 나은 설정을 적용한다. T4 기존 채점의 공통 3-gram 후보 집계와 충돌 누락을 확인했으므로 실제 후보 trace·강한 네 관계·현재 유효 종류로 다시 센다. 옛 결과와 정답 규약·분모가 다르면 구분한다 |
| 경계 | 호출자·저장·대역을 봤나 | meeting/agenda/link_graph, MeetingGenerationService, meeting_results와 meeting_result_archive, meeting_archive, 입력 파서, benchmarks/meeting 및 tests의 소비자를 조사했다. server는 요청 A에 priorNotes가 없고 관계 retry가 화자 없이 돈다. web의 SHOWN_LINK_KINDS와 같은 노트 연결 제외, overviewText의 headline 우선도 후속 이슈 변경 대상이다 |
| 되돌리기 | 복구 비용은 무엇인가 | DB 파괴 변경 없이 옛 결과 재전송을 보존한다. server 선배포가 옛 칸·배정을 받는 동안 AI rollback이 가능하다. 이미 저장·승인한 관계를 삭제하거나 재분류하지 않는다 |
| 사람에게 물은 것 | 미확정이 남았나 | 최초 확정 결정은 유지한다. 후속 추천안인 같은 회의의 강한 관계 우선·대안 없는 철회는 CANCELS도 사용자가 진행을 지시해 확정했다. 구체적인 대체 방안이 있어야 SUPERSEDES로 판정한다 |

실험 코드는 합치지 않는다. 번호 복원·선별·호출 정책은 application, 관계 조건은 domain, 모델 형식·출력 거르기·LangGraph는 infrastructure에 둔다. 첫 단계는 현재 저강도 호출에 거르기를 연결하고 두 번째 단계 이후에 계약·생성 경로를 바꾼다.

LangGraph API는 [공식 Graph API](https://docs.langchain.com/oss/python/langgraph/use-graph-api)의 Send·reducer·superstep·defer와 설치 버전을 대조한다. Context7 도구는 이 세션에 없어 공식 문서와 설치 소스를 직접 사용한다. 같은 superstep의 느린 연결 호출이 정리를 막지 않도록 요약과 연결을 별도 하위 그래프 실행으로 둔다. 모으기 노드는 자기 분기의 결과만 기다리며 최종 SUMMARY 조립에서 두 분기를 합친다. 그래프별 max_concurrency만으로 전체 모델 호출 상한이 된다고 가정하지 않고 모델 호출 경계의 공유 예산으로 묶는다.

## 건드리는 것

| 파일·영역 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| infrastructure/agent/analysis/outputs/summary_text.py (신규), analysis/agenda.py | 모델 번호 일부만 지움 | 번호·표식·깨진 꼬리·허용 문자·영어 혼잣말을 한 경계에서 정리 |
| application/dto/meeting_analysis/summary.py·meeting_links.py·result.py | 결정 목록·과거 회의 연결만 있음 | 정리·SUMMARY 안건 연결·강한/약한 관계와 승격 대상, 이전 안건 사슬의 안쪽 값 |
| domain/value_objects/meeting_link.py | 후보의 강한 라벨별 최소 질문 | 엄격한 조건 우선순위·유효 종류 짝·취소 예외·이어짐과 종료 효과 없음 |
| application/services/meeting_analysis/agenda/agenda_readings.py·agenda_summary.py | 설명·결론·남은 것과 종합 | 안건 핵심·정리 입력 조립·번호 검증·대체 사유 |
| infrastructure/agent/analysis/agenda.py·agenda_graph.py·meeting.py | 해석·결정 종합·조각 대조 | 안건별 해석과 헤드라인/정리, 출력 거르기 재사용 |
| application/services/meeting_analysis/agenda/agenda_links.py·agenda_points.py·agenda_chains.py | 이전 안건 임베딩 후보·최근 후보 하나 | 같은 회의 앞선 안건과 사슬 끝 후보, 코드 결론·남은 질문·사슬 줄이기 |
| application/services/meeting_analysis/relations/meeting_links.py, relations/proposal_candidates.py (신규) | 3-gram 상위 후보·강한 관계만 유지 | 기존 rank_fusion 재사용 RRF, 같은 회의 후보·승격 후보·엄격 검증, 이어짐도 유지 |
| infrastructure/agent/analysis/meeting_links.py·link_graph.py | 후보/검증·과거 안건 Send | 같은 회의 쌍 판정·안건 목록 판정·명제 후보/검증 병렬화, 성공/실패 단위 결과 |
| infrastructure/agent/analysis/meeting_graph.py, application/services/meeting_analysis/meeting_generation_service.py | 모든 영역이 안건 확정 뒤 시작 | A의 요약/안건 연결 병렬·B의 관계/담당 독립·영역별 callback |
| infrastructure/server/schemas/meeting_results.py·meeting_result_archive.py, presentation/schemas/meeting_input.py | 옛 wire와 보관 결과 | 새 계약 변환·선택 previous 입력·옛 보관 재전송 유지 |
| infrastructure/persistence/runs/meeting_archive.py | asdict 기반 보관·입력 digest | 새 결과 보관, 누락된 선택 입력이 옛 요청 digest를 바꾸지 않게 처리 |
| application/policies/meeting_analysis.py, infrastructure/policies/meeting-analysis.yml·prompts.yml, container/analysis_lanes.py | 옛 호출·정책·활성 프롬프트 | 채택 정책·주입·새 지시문과 배포 전 활성화 |
| tests/unit/application/meeting_analysis, tests/unit/infrastructure/agent/meeting_analysis, tests/unit/infrastructure/server, tests/e2e/pair | 옛 모양·일부 병렬성 검증 | 새 형식·실패 격리·시간 경계·왕복 검증 |
| benchmarks/meeting, docs/design/agent-graphs.md·docs/README.md | 옛 결과 소비·흐름 설명 | 실제 출력과 계측에 맞춘 소비·그래프·문서 색인 |

## 순서

```mermaid
flowchart LR
    A[1 출력 거르기] --> B[2 호환 wire]
    B --> C[3 관계 조건]
    B --> D[4 핵심 요약]
    D --> E[5 안건 사슬]
    C --> F[6 명제 검색·판정]
    E --> G[7 요청별 병렬 조립]
    F --> G
    G --> H[8 실패·계측·소비자 정리]
    H --> T[tester · 전체 검사 · 짝 검증]
```

순서 번호대로 한 단계씩 구현하고 커밋한다. 사용자의 후속 지시에 따라 단계별 diff 확인은 세션이 직접 수행한다. 각 단계의 실제 diff·검증 결과·범위를 대조하고 다음 단계로 간다. 미확정 제품 결정은 사용자에게 묻는다. 독립 tester와 최종 검증 관문은 유지한다.

### 1. 요약 출력 거르기

- 바꾸는 것: infrastructure `outputs/summary_text.py`에 순수 문자열 정리를 두고 `agenda.py`의 현행 제목·문장·headline·topic 줄 변환에서 사용한다. 대조 경위의 번호 처리는 기존 경계에 둔다. 새 정리 호출도 다음 단계에서 같은 함수를 사용한다.
- 새 정책 상수는 없다. 정규식·문자 범위는 모델 출력 형식의 규칙이므로 어댑터 옆에 둔다. 정상 수치·기술명·한자·문장부호는 남긴다. 비어 버린 출력은 복구하지 않고 기존 단위 검증으로 넘긴다. 이번 단계에서 effort나 프롬프트를 바꾸지 않는다.
- 검증: `uv run ruff check src/heymoa/infrastructure/agent/analysis/agenda.py src/heymoa/infrastructure/agent/analysis/outputs/summary_text.py`; 해당 두 파일 `ruff format --check`; `uv run pytest -q tests/unit/infrastructure/agent/meeting_analysis/test_agenda_model.py tests/unit/infrastructure/agent/meeting_analysis/test_summary_text.py tests/unit/application/meeting_analysis/test_summary_result.py`; `uv run mypy`; `uv run lint-imports --cache-dir .cache/import-linter`. 새 단언은 수정 전 구현으로 실제 실패함을 확인한다.
- 되돌리기: 이 커밋만 revert하면 옛 번호 거르기로 돌아간다.

### 2. 결과와 입력의 호환 wire

입력 호환과 결과 전송은 각각 독립 검증 가능한 커밋으로 나눈다. 아직 생성 경로는 전환하지 않는다.

#### 2.1. 이전 안건 참조 입력

- 바꾸는 것: `PriorAgendaDto`·입력 파서에 `previous`를 추가한다. 선택 필드가 없으면 옛 digest·snapshot을 유지한다. schemaVersion은 바꾸지 않는다.
- 검증: `uv run pytest -q tests/unit/presentation/meeting_analysis tests/unit/application/meeting_analysis/test_prior_agenda_archive.py tests/unit/application/meeting_analysis/test_speaker_source.py`; `uv run mypy`. 옛 digest는 변경 전 코드로 계산한 고정값과 대조한다.
- 되돌리기: 입력 값·변환을 함께 revert한다.

#### 2.2. 결과 전송과 보관 호환

- 바꾸는 것: 안쪽 결과에 선택 정리·SUMMARY 안건 연결·강한 관계를 추가하되 기존 생성자의 기본값을 보존한다. 세 종류 대상을 정확한 안쪽 참조로 표현한다. server 스키마/보관 변환에 `abstract`, `conflicts`, 확장 `meetingLinks`, 같은 회의 `agendaLinks`를 연결한다. 옛 보관 결과는 현재 관계 조건을 거치지 않으며 결과 version은 바꾸지 않는다.
- 검증: `uv run pytest -q tests/unit/infrastructure/server tests/unit/presentation/meeting_analysis tests/unit/infrastructure/persistence/test_meeting_archive.py`; `DOCS_CONTRACT_REF=origin/docs/app-604/final-summary REQUIRE_CONTRACT_TESTS=1 uv run pytest -q tests/unit/presentation/test_contract.py`. 새로운 스키마 이름은 ALIASES와 전체 대조 목록에도 등록한다.
- 되돌리기: 다음 생성 전환 전에는 additive 값·변환만 revert한다. 새 결과 보관 뒤에는 새/옛 읽기를 유지한 코드로 rollback한다.

### 3. 강한 관계와 이어짐 조건

- 바꾸는 것: domain의 기존 관계 값에 충돌과 엄격한 조건표를 넣는다. 같은 대상·팀 결정·닫힘/양립 불가/명시 대체/취소 답으로 관계를 결정한다. 취소 결정→할 일 예외를 허용하고 실행·구체화·중복을 제외한다. 약한 이어짐은 SUCCEEDS이며 대상 종료 효과가 없다. DTO 생성의 불변식도 같은 규칙을 사용한다.
- 검증: `uv run pytest -q tests/unit/domain tests/unit/application/meeting_analysis/test_meeting_links.py`에서 전체·부분 해결, 명시/암묵 대체, 취소 예외, 모름·빠진 답, 완료된 승격 할 일, 강한/약한 중복을 확인한다. 아직 옛 모델 경로가 사용하는 호환 메서드는 호출자를 전환할 때 제거한다.
- 되돌리기: 아직 새 호출에 연결하지 않은 조건을 revert한다.

### 4. 안건 핵심과 회의 정리

- 커밋 경계: 먼저 `dto/meeting_analysis/prose.py`·`analysis/outputs/prose.py`·`rendering/meeting_summary.py`에 새 두 호출의 값·모델 출력·렌더를 추가하고 독립 검증한다. 다음으로 생성자·정책·지시문을 연결한다. 그 뒤 LangGraph·조립과 호출자를 전환하고, 마지막으로 쓰지 않는 옛 호출·정책·대역을 제거한다.
- 바꾸는 것: 안건 해석 출력은 title·agenda_summary·proposals, 정리 출력은 headline·summary로 바꾼다. 안건별 병렬 해석을 모은 뒤 overview 한 호출을 실행한다. 정리는 생성 안건 요약과 안건별 결정·할 일·열린 질문/이슈를 읽는다. 조각 대조·결정 목록·topic_lines와 더 이상 쓰지 않는 코드·정책을 제거한다. 새 결과의 옛 칸은 빈 목록이다.
- 정책: 채택안대로 해석·overview effort none. 호출 시간·입력 예산과 동시 실행은 기존 정책을 잇고 안건당 한 해석으로 바꾼다. 단위 실패는 정제한 확정 안건·명제에 근거한 대체로 관측하고 정제 전 모델 원문을 되살리지 않는다.
- 검증: `uv run pytest -q tests/unit/infrastructure/agent/meeting_analysis/test_agenda_model.py tests/unit/infrastructure/agent/meeting_analysis/test_agenda_graph.py tests/unit/application/meeting_analysis/test_summary_result.py tests/unit/application/policies/test_meeting_analysis_policy.py tests/unit/infrastructure/config`; 의존·전체 타입 검사. 빈 안건·빈 출력·잘못된 근거·해석 하나 실패·취소와 overview가 모든 해석을 기다리는 순서를 검증한다.
- 되돌리기: 옛 칸을 받는 server 배포 동안 이 단계 revert가 가능하다.

### 5. 회의 안·밖 안건 사슬

- 커밋 경계: 세 단계 판정·입력 표현, 후보와 사슬의 순수 함수, 안/밖 그래프 병렬 실행, SUMMARY 조립 순서로 나누어 각각 검증한다.
- 바꾸는 것: `agenda_links.py`와 `link_graph.py`의 안건 경로를 고친다. 회의 안은 앞선 모든 안건, 밖은 임베딩 상위 10과 사슬 끝 후보다. 소속 명제 최대 8줄·코드 결론/질문을 만들고 생성 요약은 넣지 않는다. 묶음 크기 3·medium을 정책에 둔다. 안/밖 모델 호출은 전부 Send로 돌리고 알려진 조상과 현재 회의 결과를 합쳐 바로 앞 하나로 줄인다.
- SUMMARY에 결과를 연결하되 요약 글 생성은 하위 요약 그래프로 독립 실행한다. 연결 실패는 그 묶음만 빠지고 실패 수를 보존한다. 같은 회의 ref는 SUMMARY 섹션과 같은 확정 결과에서 만든다.
- 검증: `uv run pytest -q tests/unit/application/meeting_analysis/test_agenda_links.py tests/unit/infrastructure/agent/meeting_analysis/test_link_graph.py tests/unit/infrastructure/agent/meeting_analysis/test_agenda_graph.py`; A→B→C·안/밖 중복·동점·순환 입력·없는 조상·첫 회의·실패 묶음·역순 완료를 확인한다.
- 되돌리기: SUMMARY 선택 연결을 비우고 이 경로를 revert해도 글 요약은 동작한다.

### 5.1. 같은 논의의 재검토와 최신 시간순 연결

사용자는 기존 안건만으로 회의를 한 건씩 분석해 연결을 검증하고, 같은 주제의 재논의도 시간축에서 이어 보도록 확정했다. `exp/app-604-agenda-boundary-links`의 사전등록과 보관 응답을 근거로 한다. 회의 밖 전체 과거 후보를 넣은 실험은 제품의 검색 범위와 다르므로 검색 재현율이나 전체 품질의 증거로 사용하지 않는다.

```mermaid
flowchart LR
    E[고정 안건 연결만 실험 · 회의별 직접 확인] --> P[중심 논점과 재논의 프롬프트]
    P --> S[관련 후보 중 최신 하나 선택]
    S --> T[독립 tester · 응답 재생 · 검사 넷 · pair · 교차 리뷰]
```

- 첫 커밋: infrastructure `prompts.yml`의 `meeting/agenda-chain`만 측정한 후보로 교체한다. 제목·소속 명제·결론·질문에서 구체적 중심 논점을 판단하고, 부수적 공통 단어만으로 묶지 않는다. 같은 사안의 재검토·상태 보고도 허용한다. 다른 생성 단계·모델·effort·검색·배치·공유 호출 예산은 유지한다. 프롬프트 로딩·안건 SDK 검사와 실제 저장 응답의 후보 목록 대조로 검증한다.
- 둘째 커밋: application `agenda/agenda_chains.py`의 `chain_links`는 linked 또는 earlier인 엄격한 과거 후보 중 `AgendaPoint.order`가 가장 늦은 하나를 고른다. 조상 제거로 관련 후보를 전부 잃는 경로와 더는 쓰지 않는 priors 인자를 제거하고 infrastructure `agenda_link_graph.py` 호출자를 맞춘다. `ancestors`는 검색 후보 확장에 계속 사용한다. 새 자료형·상수·잠금·계약 필드는 없다.
- 검증: `test_agenda_chains.py`, `test_agenda_links.py`, `test_link_graph.py`와 SDK 경계 검사를 실행한다. 이른 단계만 있는 응답, 옛 direct/새 earlier 경쟁, A→B→C 뒤 E의 C 선택, 최신 무관 후보 제외, 회의 안 ref, 역방향 거절을 확인한다. 저장된 실제 응답을 제품 선택기로 다시 읽어 실험 결과와 대조한다. 유료 중간 단계 생성은 하지 않는다. 실패 묶음·취소·빈 후보의 기존 처리는 유지한다.
- 마지막 관문: 독립 tester·검사 넷·고정 APP-1151 이미지의 새 pair·최신 diff 교차 리뷰를 수행한다. 이전 이미지의 pair 성공을 새 코드 검증으로 대신하지 않는다. 결과·실비·실패 회차와 적응적으로 바뀐 프롬프트/선택기를 구분해 S3와 기존 PR에 기록한다. 진단 정답 표본을 전체 정확도로 확대하지 않는다.
- 되돌리기: 두 구현 커밋을 revert하면 옛 판정과 선택으로 돌아간다. 이미 서버에 저장된 연결은 자동 재분류하지 않고 재분석으로 정정한다.

### 6. 명제 검색과 관계 병렬 판정

- 커밋 경계: 쌍 질문의 DTO·모델 경계, 후보 검색·조건표 연결, 같은/이전/승격 그래프 전환, 옛 모델 경로 정리로 나누어 검증한다.
- 확정한 검색 정책: 같은 회의는 안건 범위 없이 유효 종류·앞선 시각을 통과한 명제 가운데 글자 상위 4개를 고르고 12쌍씩 판정한다. 회의 사이 RRF는 상위 12개, 문턱은 기존 운영 값 글자 0.1·의미 0.3이다. e5의 의미 문턱 0.8은 옮기지 않는다. 모두 application 정책과 YAML에서 설정한다.
- 바꾸는 것: 기존 rank_fusion과 임베딩 port를 재사용해 지난 명제를 글자·의미·최근성 RRF 상위 12로 고른다. 같은 회의는 T3 쌍 질문을 medium으로 병렬 판정하며 뒤 명제마다 강한 관계 중 최근 앞 하나를 남기고 강한 관계가 없으면 최근 이어짐 하나를 남긴다. 이전 회의와 승격 항목은 후보→검증 두 단계로 판정한다. 같은 회의·이전 회의·승격 끝점을 보존하고 강한 관계/이어짐으로 나눈다.
- 먼저 `input.py`·`meeting_links.py` DTO와 `meeting_input.py` 파서에 선택 task_status를 추가한다. `meeting_archive.py`는 현재/이전 명제의 None 필드를 빼서 옛 digest·snapshot을 보존한다. 이전 안건 digest 고정값과 새 상태별 parser·snapshot·digest를 검증하는 별도 커밋으로 나눈다.
- 완료된 할 일은 server가 주는 현재/이전 명제의 task_status와 승인 항목의 현재 task_status로 양쪽에서 제외한다. 누락·null은 미상이며 원본 명제의 OPEN/CLOSED로 완료를 추측하지 않는다. 원문에서 완료 보고인 후보도 채택 판정 정의에 따라 제외한다. 벡터가 없는 항목은 의미 축에서만 빼고 센다.
- 검증: `uv run pytest -q tests/unit/application/meeting_analysis/test_meeting_links.py tests/unit/application/meeting_analysis/test_project_candidates.py tests/unit/infrastructure/agent/meeting_analysis/test_link_graph.py`; 같은 회의 최신 선택·종류 짝·이어짐 전송·명시 대체/전체 해결·후보 밖 번호·임베딩 실패·정상 빈 후보와 전부 호출 실패의 차이를 확인한다.
- 되돌리기: 선배포 server가 옛 관계 결과도 받으므로 옛 경로로 revert 가능하다. 승인한 관계를 바꾸지 않는다.

### 6.1. 후속 확정 관계 선택과 철회 분류

- 바꾸는 것: application `relations/relation_links.py`의 최근 하나 선택에서 강한 관계 여부를 시각보다 먼저 비교한다. 도메인 조건표의 쌍별 종류 우선순위는 유지한다. `prompts.yml`의 검증·쌍 질문은 구체적인 대체 방안이 있어야 replaces에 예라고 답하도록 명확히 한다. 대안 없는 철회는 cancels에 예다. 새 상수·잠금·wire 필드는 없다.
- 검증: `uv run pytest -q tests/unit/application/meeting_analysis/test_relation_pair_links.py tests/unit/domain tests/unit/infrastructure/agent/meeting_analysis`; 전체 Ruff·mypy·의존 검사. 이전의 강한 관계와 최근 이어짐이 경쟁하는 입력 및 역순 완료를 확인하고, 강한 우선 비교를 제거하면 새 단언이 실패해야 한다. 완료된 과거 실험의 원시 결과는 보존하고 새 선택의 재계산은 모델 재실행·실측 지연과 구분한다.
- 되돌리기: 선별·프롬프트 커밋을 함께 revert한다. 새 정책을 적용해 저장한 기존 관계는 재분류하지 않는다.

### 7. 요청별 병렬 조립과 callback

- 바꾸는 것: `meeting_graph.py`가 요청별 경로를 고른다. A는 확정 뒤 요약/안건 연결을 병렬로 모아 SUMMARY, B는 같은/이전/승격 판정과 담당·기한을 안건 확정 없이 시작한다. 옛 배정도 들어오면 지정 영역을 실행하되 새 생성의 안건 연결은 SUMMARY만 소유한다. 옛 project-relations 모델 호출·판정을 제거하고 필요한 승인 후보 조회만 유지한다.
- 강한 관계는 conflicts, 이어짐은 meetingLinks로 실제 보관·callback에 싣는다. 새 생성의 옛 칸은 빈 목록으로 유지하고 이미 보관된 옛 결과는 원래대로 재전송한다. 모델 호출 경계에 공유 동시 실행 예산을 주입해 중첩 그래프의 max_concurrency가 곱해지지 않게 한다.
- 검증: `uv run pytest -q tests/unit/application/meeting_analysis tests/unit/infrastructure/agent/meeting_analysis tests/unit/infrastructure/server`; `uv run pytest -q tests/integration/test_meeting_execution.py tests/integration/test_meeting_analysis_runs.py tests/integration/test_meeting_analysis_progress.py`. 막힌 호출 대역으로 B의 담당이 먼저 callback되고 A의 overview가 연결을 기다리지 않음을 확인한다.
- 되돌리기: 호환 server를 유지한 채 이전 AI 배포로 rollback한다. 새 보관분 읽기는 유지한다.

### 7.1. 변경 구성의 비교 실험과 정책 선택

- 실험 정의·manifest·보고서는 `exp/app-604-transfer`에, 동결 입력·실행 도구·원시 결과는 `~/heymoa-experiments/final-summary/transfer`에 둔다. 제품 코드 SHA와 실행 도구·입력·프롬프트·스키마 지문을 남긴다. 실험 브랜치의 연구 코드를 제품으로 옮기지 않는다.
- 기존 실제 후보 trace와 정답부터 대조한다. T3의 전체 회의 후보 수, T4의 운영 임베딩 후보 수·문턱은 모델을 부르기 전 정답 담김으로 줄인다. 이후 후보→검증과 쌍 판정·안건 연결의 현재 제품 경로를 한 축씩 비교한다. 바깥 모델 호출 경계에 같은 상한을 적용한다.
- 원본 정답에서 현재 제품 종류·시각 범위 밖인 쌍, 불일치·미상·실패를 별도로 센다. 강한 네 관계와 SUCCEEDS, 후보 누락과 판정 누락을 나눠 기록한다. 더 나은 후보는 기준과 순서를 교대로 두 번 반복하고 조정에 쓰지 않은 묶음에서 확인한다.
- 채택: 공통 유효 정답에서 강한 정답 수가 줄거나 합의된 오탐이 늘어난 후보는 제외한다. 남은 후보 가운데 가장 낮은 추론 강도, 영역 지연, 실비 순으로 고른다. 추론 상한은 medium이며 적은 표본으로 통계적 비열등성을 보장했다고 쓰지 않는다. 더 나은 후보가 없으면 현재 기준 정책을 유지한다.
- 실측에서 드러난 취소·대체 및 실행·구체화의 혼동은 확정한 질문 뜻을 구체화해 비교한다. 질문·종류·우선순위는 유지하며 같은 구성에서 지시문만 먼저 바꿔 잰다. 원본 주입 의도와 현재 원문 판정은 따로 남기고, 묶음 명제의 일부 변경 등 미확정 쌍은 종류 정답으로 만들지 않는다.
- 같은 회의는 보존한 HTTP 응답을 제품 변환기로 복원해 후보 담김·쌍 판정·최근 대상 하나 선택을 따로 센다. 지정된 주입 대상이 최신 선택에서 빠진 것을 모델 오답으로 합치지 않는다. 24개 묶음이 12개보다 늦고 강한 쌍 정답도 줄어, 병렬 여유를 쓰는 6개 묶음을 추가 비교한다. 확인용 묶음의 출력은 이 선택에 사용하지 않는다.
- 최초 선택한 후보 8개·묶음 6개 안은 확인 회차에서 지정한 강한 대상이 기준보다 줄어 비채택한다. 후속은 후보 4개를 유지한 작은 묶음을 비교하며, 이후 대조 집합은 이미 확인한 검증 집합임을 명시한다. 원문 재검토의 정확한 종류 미확정 두 쌍은 최초 주석·채점을 보존하고 동일한 정정을 모든 구성에 병기한다.
- 안건 연결은 같은 11회의·합의 80안건에서 3개/low·6개/medium·1개/medium을 비교했다. 앞의 두 조건은 정답이 줄고 마지막 조건은 오탐이 늘어 기존 3개/medium을 유지한다. 선택을 고정한 뒤 미사용 15회의도 실행했다. 원시 수치와 선택 근거는 외부 실험 폴더의 `agenda-selection-decision.json`·각 조건 `*-score.json`을 정본으로 둔다. 이 비교 회차는 모두 실제 HTTP이며 실패·사용량 미확인 0건이다. 앞선 중단 2회차는 비교에서 제외하고 원시 기록·비용 영수증을 유지한다. 통계적 비열등성이나 전체 후보의 최적임을 주장하지 않는다.
- 전체 SUMMARY도 출처별 대표 회의 3건을 실제 안건 확정→본문/정리·안건 연결 그래프로 실행했다. 세 건 모두 대체·해석 누락 없이 완료했다. 이는 내용 품질의 정답 채점이나 DB·실서버 왕복을 대신하지 않는다. 원시 결과는 `runs/summary-native-representatives-r1`에 보존한다.
- 후속 확정: 같은 회의는 강한 관계 우선·그 안에서 최근 하나이며, 대안 없는 철회는 CANCELS다. 이 결정을 6.1에 반영한 뒤 실제 관계 비교를 이어간다. 전체 검증 집합 중 이미 읽은 부분은 새 미사용 표본으로 부르지 않는다.
- 동시16 호출의 최대 비용 예약으로 같은 회의 후보안과 이전 회의 확인 기준이 중단됐다. 무효 회차로 보존하며 같은 회의는 기준4/12를 유지한다. 이전 회의 지침 보완은 같은9회의·실제 임베딩·같은 모델/정답을 호출 상한8·회의 동시2로 맞춘 품질 전용 비교로 확인한다. 제품 상한16은 유지하고 이8호출 조건의 지연은 성능 채택에 쓰지 않는다. 앞서 동일16호출로 잰27회의의 지연은 별도 보고한다.
- 검증: 무료 입력 변환·참조·후보 집계 preflight, 승인한 누적 상한 안의 제품 실행, 원시 결과 재집계, 선택 정책을 반영한 관련 단위 검사. 최종 반복 측정은 8단계의 재시도·실패 경계를 반영한 코드로 수행한다. 과금 상한이 확정되기 전에는 유료 호출하지 않는다. 제품 의미나 호환·배포 순서 변경이 필요하면 사용자에게 묻는다.
- 되돌리기: 선택 정책 커밋만 revert한다. 동결 입력·원장·원시 결과는 보존한다.

### 8. 재시도·계측과 소비자 정리

- 바꾸는 것: `_generate/_invoke`의 실제 파싱 경계까지 유한 재시도 안에 넣고 일시적 invalid_prompt·stream 중단·출력 검증·취소를 구분한다. 재시도 횟수·간격·메모리 수명·포기 뒤 단위/영역 실패·실행 소유권을 기존 정책과 원장에 연결한다. SDK 중복 retry와 노드 단위 retry를 겹치지 않는다. 전부 실패와 성공한 빈 판정의 차이를 observer에 남긴다.
- 기존 measure·LLM 호출 기록을 사용하고 노드 로그를 새로 넣지 않는다. benchmarks/meeting 소비자·대역·루브릭, agent-graphs와 색인을 실제 결과로 갱신한다. prompts.yml의 새 본문은 배포 등록/활성화 경로를 사용해 DB의 옛 활성 프롬프트가 새 스키마로 호출되지 않게 한다.
- 프로젝트 관계 benchmark도 고정 승인 후보를 운영의 후보→조건 검증 그래프로 실행한다. 새 `links`와 단위 실패를 기록하고 옛 결과 독자는 유지한다. 옛 관계·할 일 변경 정답은 새 정의로 임의 변환하지 않고 미적용으로 남긴다.
- 검증: `uv run pytest -q tests/unit/infrastructure/agent/meeting_analysis tests/unit/infrastructure/observability/test_meeting_analysis.py tests/unit/scripts/test_activate_prompts.py`; `uv run pytest -m "benchmark and not eval" tests/unit/benchmarks/meeting`. 단위 모델 오류·재시도 예산 소진·취소·누적 결과 중복·프롬프트 버전과 오류 지표를 확인한다.
- 되돌리기: 직전 프롬프트 활성화와 코드 배포를 한 쌍으로 되돌린다. 사용자 승인 결과는 그대로 둔다.

### 8.1. 독립 사전 검토의 소유권·대기 시간·퇴역 소비자 수정

- 확정 안건 제목은 server 소유 입력으로 보존한다. `agenda_graph.py`에서 확정 제목 전체에 적용하던 모델 출력 필터를 제거한다. 모델이 만든 제목·요약과 첫 명제에서 고르는 대체 제목은 계속 거른다. 정상 해석·실패 대체·명제 없는 안건 모두에서 기존 제목과 id가 그대로 나가야 한다.
- 정식 축소 리뷰에서 공용 settler의 필터가 실시간 경로까지 적용되는 결함을 확인했다. 공용 출력 변환은 원래 공백 정리만 하고, 회의 뒤 SUMMARY의 조립과 benchmark에만 제목 필터 변환을 주입한다. 필터 뒤 빈 답은 파싱과 함께 기존 유한 재시도·사용량 측정 안에서 처리한다. 실시간·회의 끝 마무리의 영어·표식 제목은 기존 동작을 유지한다. 실제 SDK로 경로 격리와 실패 뒤 복구·예산 소진을 검증한다.
- 공유 모델 호출 상한은 프로세스 전체 16을 유지한다. 안건 확정·해석·정리의 단위 기한은 자리를 얻은 뒤 시작한다. 단위와 실제 모델 호출이 같은 task에서 중첩 예약해도 한 자리만 사용하도록 infrastructure의 호출 자원으로 조립한다. 대기 중·실행 중 취소는 전파하고 자리는 항상 반환한다. 전체 실행 기한은 대기 시간도 포함해 계속 적용한다. 파일 잠금·새 wire 필드는 추가하지 않는다.
- 옛 관계 뜻과 판정자를 연결한 `benchmarks/meeting_links/replay.py`는 호출자가 없는 퇴역 실행기이므로 제거한다. 옛 입력·정답·보고서와 결과 독자는 보존한다. 현재 제품의 benchmark와 등록한 비교 실행기를 사용하며 새 관계를 옛 정답으로 채점하지 않는다.
- 검증: 저장된 `[긴급]`·영어·번호 형태 제목의 보존, 슬롯 대기가 단위 기한보다 길어도 정상 결과 생성, 중첩 예약 한 자리와 두 task의 공유 상한·취소 반환을 무료 대역으로 확인한다. 독립 tester·관련 benchmark·전문 검사를 다시 수행한다. 시간 경계가 달라진 전체 SUMMARY는 실제 제품 경로로 다시 측정한다.
- 되돌리기: 소유권 보존과 시간 경계 수정은 각각 독립 커밋으로 둔다. 시간 경계 수정은 호출 자원과 주입을 함께 되돌린다.

## 구현 체크포인트

- 1~5단계는 커밋별 diff 직접 검토를 마쳤다. SUMMARY 병렬 조립까지 관련 720개 테스트가 통과했다.
- 6단계의 이전 회의 RRF 검색과 같은 회의 병렬 쌍 판정을 연결했다. 두 범위는 독립 그래프로 실행하고 같은 회의는 뒤 명제마다 최근 앞 하나를 남긴다. 승격 항목도 현재 승인 후보를 같은 후보→검증 그래프로 판정한다. 강한 관계와 SUCCEEDS는 기존 결과를 덮어쓰지 않고 합쳐 보관·전송한다.
- 안건 표현·후보·사슬은 기존 application의 agenda 영역으로 옮겼고, 명제 조건 답의 복원·축약은 relations/relation_links.py로 분리했다. 기존 승격 후보 수집은 서버의 최신 판을 합친 뒤 완료된 할 일을 제외해 옛 색인의 열린 항목으로 되살리지 않는다.
- 사용자가 세 가지 추천안을 모두 확정했다. 같은 회의의 전체 범위 글자 상위 4개·12쌍 묶음, RRF의 기존 운영 문턱·상위 12개, server의 선택 taskStatus 입력을 적용한다. APP-1151에 현재·이전 명제의 실제 업무 상태를 일괄 조회하는 변경을 반영했다.
- 선택 업무 상태의 입력·보관 호환과 현재/이전/승격 후보의 완료 제외를 확인했다. 입력·보관 관련 76개, 계약 대조 8개가 통과했으며 새 parser·완료 제외·의미 후보·같은 회의 관계 검증은 수정 전 코드에서 실제 실패했다. 같은 회의 병렬 판정 뒤 관련 667개와 전체 타입 검사가 통과했다. 비교 대상 DTO를 통일한 뒤 관계·요약 관련 472개가 통과했다.
- 승격 항목의 공통 그래프를 실제 서비스에 연결하고 옛 프로젝트 대비 호출 의존과 사용하지 않는 조립을 제거했다. 승격 조회 실패를 정상 빈 결과로 숨기지 않으며, 성공한 회의 관계는 남긴다. 관련 단위·통합 867개와 전체 타입 검사가 통과했다. 실제 모델 경계를 거치는 강한/약한 관계의 합산 검사는 변경 전 서비스에서 모두 실패했다. 옛 benchmark 전용 모델·정책·소비자는 8단계에서 정리한다.
- 첫 회의 관계의 priorNotes 조건을 제거하고 바깥 안건 확정을 SUMMARY 하위 그래프로 옮겼다. 관계·담당은 독립 실행한다. 최종 안건 확정과 요약·관계·담당 모델에는 같은 호출 상한을 주입했다. 관련 174개와 전체 타입·의존 검사가 통과했고, 옛 호출 본문에서 동시 실행 7개를 허용하던 결함으로 새 검사가 실패함을 확인했다.
- 파싱·DTO 변환·요약 출력 거르기를 같은 재시도 안으로 넣었다. 실제 SDK와 무료 SSE 대역으로 invalid_prompt·본문 없는 종료·잘린 JSON 응답·incomplete를 재현하고 복구·예산 소진·영구 거부를 확인했다. 관련 375개가 통과했고 옛 코드에서는 새 스트림 검사 8개 중 6개가 실패했다. canonical error_type이 축약 code보다 우선하며 알 수 없는 오류와 명시적 요청 오류는 재시도하지 않는다. SDK가 response.failed의 상세 본문을 버린 경우는 빈 스트림 오류로만 식별한다.
- 관계 실행은 단위별 completed·failed·checked를 내부 보고로 모은다. 최종 판정이 전부 실패하면 RELATIONS를 실패로 내고, 후보 단계만 성공한 것을 최종 성공으로 세지 않는다. 정상 무관 판정·일부 범위의 정상 결과·대상 없음은 구분한다. 관련 단위·통합 882개가 통과했고 옛 서비스 조립에서는 실패 은폐·정상 빈 결과 손실 검사 3개가 실패했다. 실행 보고 수치는 wire에 추가하지 않는다.
- 요약 보고·observer·benchmark에서 퇴역한 종합·대조 필드를 제거하고 overview를 기록한다. 새 abstract와 안건 summary는 등급·주장·요약 손실 채점에 포함한다. 안건 전체 소속을 문장의 명시적 인용으로 꾸미지 않는다. benchmark는 실제 같은 회의·안건 연결 그래프를 실행하며 이전 회의 입력에 임베딩 경계가 없으면 호출 전에 거절한다. benchmark 38개와 전체 타입 검사 1,333개 파일이 통과했다. 그래프 문서·색인을 현재 위상에 맞췄다.
- 새 여섯 프롬프트는 옛 호출과 다른 키를 사용한다. 기존 배포의 activate_prompts 태스크가 마이그레이션 뒤·서비스 교체 전에 yml을 한 트랜잭션으로 등록·활성화한다. 실제 운영 활성화·배포는 하지 않았다. 정책·활성화 실패 경로 관련 188개가 통과했다.
- `exp/app-604-transfer` @ `7a53902d`에 현재 제품 `3ea62779`의 답 포함 검증까지 반영한 비교 실험을 사전등록했다. 무료 선별에서 같은 회의 주입 양성 30개 중 후보 4개는 29개, 8개는 30개를 담았으며 더 큰 후보 수의 추가 회수는 없었다. 이는 검색 담김이고 모델 품질·지연 결론이 아니다. 운영 임베딩 대상은 고정 12묶음의 36회·서로 다른 본문 686개다. T2는 동결 9묶음의 전체 26회의·189안건을 읽고 과거 회의의 b3t r0 사슬만 공통 입력으로 고정했다. 과금 상한을 질문한 상태이며 유료 호출은 0건이다. 상한 미확정 record는 HTTP 클라이언트를 만들기 전에 거절함을 다시 확인했다.
- 독립 tester가 빈 배열·일부 P/H 답 누락·한 번호 반복, 안건 후보 쌍 누락이 정상 무관으로 숨는 결함을 실제 SDK·그래프로 재현했다. `a868cec4`에서 전체 기대 답 포함을 검사하되 완전한 답의 중복은 기존 선별에 맡겼다. 명시적 무관·새항목 대조군은 유지한다. tester는 설정/대역 인자를 되읽는 검사 3개·41줄을 삭제하고 회귀 검사 12개·206줄을 추가했다(`d510c1c`, `2495e5b`, `8c06d1b`).
- 새 짝 모델은 Settle·Prose·Overview·후보·조건 질문·안건 쌍을 실제 번호로 답한다. SDK→회의 그래프 검사 3개가 통과했고 옛 대역에서는 2개가 실패했다. 실서버 pair의 옛 칸·배정을 새 계약으로 이관해 18개가 수집된다. 수집과 모델 대역 검사는 APP-1151 실서버의 실행 성공이 아니다. 당시 APP-1151은 Todo였고 구현 이미지의 검증은 남아 있었다. 최신 실제 실행은 아래 §8.2에 기록한다.

### 8.2. APP-1151 고정 이미지와 실제 pair

2026-10-18 서버 `5caa1905`와 이미지 `heymoa-app:app1151-5caa1905`가 준비됐다. AI 담당자가 독립 compose project·runner를 단독 실행하고 서버 담당자는 이미지 고정과 서버 오류 분석을 맡는다. 공유 증거는 `/tmp/app-1151-pair/`에 두며 키·env 원문은 남기지 않는다.

pair compose와 이미지 존재 검사는 같은 선택 이미지 설정을 사용하고, 서버의 `ANALYSIS_FINAL_SUMMARY_INPUTS`를 pair에서 활성화한다. 실제 앱·HTTP·DB·callback과 로컬 SQS 에뮬레이터를 쓰되 LLM은 로컬 fixture다. 요청 A SUMMARY와 요청 B RELATIONS·ITEM_ENRICHMENT, callback 원문과 public summary의 lead·안건 요약, project meeting-links의 APPROVED 끝점·판과 저장 안건 ID를 함께 대조한다. 빈 제목 채움·완료 업무 제외·previous 사슬은 실제 fixture가 해당 입력을 만들었는지 먼저 확인하고 검증 범위를 기록한다. 원래 pair 회귀도 실행하며 실패·skip를 통과로 세지 않는다.

검증 대상은 AI 테스트 `7076d967`, AI 이미지 `heymoa-ai:app604-e6835e00`(`88b68ab0`), 서버 `5caa1905`와 이미지 ID `b1a4f458`이다. 이미지 빌드 뒤 AI 제품 소스·정책·마이그레이션은 같고 pair 설정·테스트만 바뀌었다. fake-model은 네이티브 `up --build`로 매번 다시 빌드하므로 태그를 불변 이미지 고정으로 부르지 않는다. 회차별 실제 이미지 ID와 소스 해시는 공유 manifest/result에 남긴다.

| 실행 | 결과 | 근거 |
|---|---|---|
| 기존 회의 baseline | 18/18 통과 | `baseline-evidence/` 원문 보존 |
| previous 단독·보강 회의 모듈 | 각각 1/1·30/30 통과 | `previous-isolated/`, `meeting-expanded/`; 새 DB에서 독립 실행 |
| 재처리 A 단독 | 1/1 통과 | `reprocess-isolated/`; 새 DB |
| 전체 pair 재실행 | 100/100 통과, 실패·오류·skip0 | `full-pair-r2/`, native254.96초, exit0 |
| 보강 단언의 응답 변조 | 24/24와 재처리3/3 검출 | 정상 대조군 통과 뒤 실제 HTTP/SQL 응답 복사본 한 필드 변경으로 AssertionError; DB·제품 소스 변경 없음 |

전체 pair 첫 실행은99/100이었다. `test_live_reprocess.py`가 화자 분리 잡 없는 A에 옛 SUMMARY+RELATIONS를 기대했다. 서버 담당자와 실제 요청1건의 `[SUMMARY]`, TERMINAL/SUMMARY 성공, 공개 REVIEWABLE·후속영역 SKIPPED, 고정 dispatch 소스를 대조해 테스트 이관 누락으로 확인했다. `7076d967`에서 요청 원문·callback·public flow를 함께 단언하고 fresh DB 단독/전체를 다시 실행했다. 서버·AI 제품 코드는 바꾸지 않았다.

서버 담당자의 최종 독립 조회와 주 세션의 별도 실행이 모두 통과했다. 최종 읽기 대조는 회의8건의 lead/headline·안건 제목/요약 원문 일치와 주요 두 회의의 안건 ID 원문 일치, 프로젝트 전체 공개 응답의 conflicts8·meetingLinks6·agendaLinks8, APPROVED itemId/revision/kind/reason/evidence와 실제 저장 안건 양끝을 확인했다. 이전 업무 입력의 실제 OPEN과 여러 요청 입력에 비어 있지 않은 previous가 등장한32회(고유 연결 수가 아님), 빈 제목 채움·기존 제목 보존도 확인했다. 영구 pair는 요청 B 양쪽 영역 성공 전후의 승인 업무8열(id/revision/status/내용/담당3/기한)을 비교한다. 공유 증거는 `/tmp/app-1151-pair/`이며 원문에는 요청 입력·callback만 남기고 자격 증명을 포함하지 않는다.

실제 pair의 강한 종류는 CONFLICTS_WITH, 약한 종류는 SUCCEEDS다. 나머지 강한 종류 각각을 실제 pair한 것은 아니다. 미검증 범위는 실제 LLM 품질·운영 성능, 같은 회의 임시 ref 관계, COMPLETED/CANCELLED 업무, 옛 packet의 실제 서버 왕복이다. 일반 전체 검사는 처음 채팅 취소·잠금 대기5실패(4749통과·1xfailed)가 있었고 원인은 미확정이다. 관련 모듈은 수정 없이10통과, pair 기동과 겹치지 않은 전체 재실행은4754통과·1xfailed(exit0,276.19초)다. 첫 실패는 지우지 않고 `ai-gate-investigation.md`에 보존한다. 계약3570618은 fetch한 docs `origin/main@a16a4e0c`에 아직 포함되지 않았다.

### 8.3. 안건 제목과 주제 구분 보정

- 사용자가 제공한 RAG 실습 타임라인의 추상적인 제목·동일 제목 반복을 근거로, 특정 단어 치환 대신 생성 기준을 수정한다. `agenda/settle`은 교육·실습의 실제 대상과 핵심 질문으로 묶고 같은 목표의 조작 단계는 합친다. `live/agenda_close`의 기존 묶음 절차는 유지한다. 두 프롬프트 모두 먼저 정한 묶음 전체를 대표하는 자연스러운 명사구로 제목을 짓고, 지시문의 문장 틀·자리표시자나 대상 없는 행위명을 옮기지 않는다. 제목 때문에 소속을 더 나누지 않는다.
- 모델이 서로 다른 새 안건에 같은 제목을 붙이면 기존 유한 재시도·실패 경로로 보낸다. 공백을 정리한 제목별로 저장된 개수까지 보존하고, 그보다 늘어난 중복은 거절한다. 같은 번호의 중복 응답은 기존 첫 답 선택 규칙을 유지한다. SUMMARY 출력 필터 뒤에 새로 생긴 중복도 검증한다.
- 종료 확정이 끝까지 반영됐을 때 재사용하는 경계와 확정 제목·ID 보존은 유지한다. 매 SUMMARY마다 재생성하거나 제목의 특정 낱말을 코드로 삭제하지 않는다. 호출 수·모델·effort·wire는 바꾸지 않는다. 배포 시 기존 activate_prompts가 바뀐 두 본문을 등록·활성화해야 한다.
- 제공된 결과는 웹의 타임라인 내보내기다. 같은 주제 재등장의 반복과 생성 순서/인용 시각 혼용에 따른 구간 역전은 웹의 별도 경계다. 이 단계의 제목 개선으로 웹의 시간 구간이나 기존 명제 종류까지 수정했다고 쓰지 않는다.
- 검증: 실제 SDK의 종료/회의 뒤 안건 경로·handoff·저장 제목 보존·프롬프트 활성화 관련 검사를 수행한다. 프롬프트 문자열을 되읽는 테스트는 추가하지 않는다. 보고된 내용으로 재구성한 사례와 일반 업무 사례의 소규모 실제 모델 비교는 원래 전사 재생과 구분하고, 같은 승인 누적10USD 원장·남은 상한 안에서만 수행한다. 입력/프롬프트/정책/비용/출력과 실패를 기록한다. 그 뒤 독립 tester와 전체 검사를 수행한다.
- 되돌리기: 두 프롬프트 변경과 활성 버전을 함께 되돌린다. 기존 저장 안건을 일괄 변경하거나 서버/웹 코드를 이 커밋에 섞지 않는다.

실제 모델 비교는 `exp/app-604-agenda-title-quality@ac31252b`에 정의·입력/소스 지문·실비·결과 지문을 기록했다. 제품 `be676e3b`와 선택안의 두 소스 파일 해시가 일치한다. 사용자 결과를 재구성한 RAG10항목과 별도 일반 업무6항목의 두 사례를 종료(none)·회의 뒤(medium) 실제 settler로 두 번씩 실행했다. 원래 전사·전체 SUMMARY 그래프 재생이나 통계적 품질·지연 검증은 아니다. 원문과 명제 소속은 `/tmp/app-604-agenda-title-quality/`에서 직접 대조했다.

| 조건 | RAG 종료 안건 수, 반복1/2 | RAG 회의 뒤 안건 수, 반복1/2 | 판단 |
|---|---|---|---|
| 기준 a9fe7a6a | 6/6 | 1/1 | 회의 뒤 제목·내용이 큰 실습 하나로 합쳐짐 |
| 초기 후보152463bf | 10/10 | 3/2 | 실습 조작마다 안건을 만들어 비채택 |
| 후보2 e1d7d0df | 10/7 | 4/2 | 단계 묶음 보완에도 과분할 잔존 |
| 후보3 7c4bb4a5 | 10/9 | 2/1 | 기존 종료 절차 복원만으로 부족 |
| 최종 후보 be676e3b | 5/5 | 2/2 | 묶음 우선의 짧은 제목 지시 채택 |

개수 자체가 정답은 아니다. 최종안의 종료 제목은 자료 업로드 형식·JupyterLab 접속 제한·노트북 설정과 메타데이터 처리·임베딩/DB 구성·RAG 답변 품질처럼 소속 내용을 나타냈고, 회의 뒤에는 메타데이터 처리와 RAG 구성·테스트를 구별했다. 일반 업무의 로그인/배포와 인스턴스 비용 두 주제는 모든 조건에서 보존됐다. 입력이 짧아 실제 회의의 모든 재발을 막았다는 결론은 내리지 않는다. 총40 HTTP 호출은 실패·무가격0, 실비$0.012939600이며 기존 누적10USD 원장의 보수적 잔액은$1.27572346이다. 후속 후보는 앞 기준 결과를 재사용했으므로 균형 순서 성능 비교가 아니다.

독립 tester의 SDK 회귀10개는 중복 거절·복구·예산 소진·필터 뒤 중복·저장 중복 개수와 첫 응답 보존을 확인했다. 기준 a9fe7a6a에서는 초기9개 중7개가 실패하고,152463bf에서는 저장 개수 초과 회귀1개가 실패했다. 현재10개 통과와 실제 import 경로·종료 코드를 주 세션이 대조했다. 프롬프트 문자열 검사로 품질을 주장하지 않는다.

제품 `be676e3b`의 후속 전문 검사는 Ruff·포맷·mypy·import-linter 모두 exit0, APP-604 계약 브랜치 기준 기본 pytest4764 passed·1 xfailed·1645 deselected(317.36초, exit0)다. XML4765건과 실패/오류0, 기존 계약 관계 종류의 예상 실패1건을 별도로 대조했다. 일반 검사가 끝난 뒤 pair를 시작해 이전의 동시 기동 경합과 구분한다. 증거는 `/tmp/app-604-agenda-title-quality/ai-checks/`다.

추가 실제 SUMMARY 확인에서 문장 뒤 홀로 남은 `/`를 직접 발견했다. 출력 정리 후 문자·숫자가 없는 조각은 내용으로 받지 않도록 공용 요약 필터를 보완한다. URL·경로·수치·수식은 보존하고, 전부 제거된 출력은 기존 빈 출력 재시도·실패 경로를 유지한다. 같은 녹음 응답을 새 필터로 재생해 꼬리 제거를 대조하며 SDK 실패·복구와 최종 전문/pair 검사를 다시 수행한다. 필터만 바꾸므로 새 과금으로 다른 답을 받아 문제를 감추지 않는다.

추가 SUMMARY 실측의 첫 HTTP16 회차는 대표3회의 중2건만 대체 없이 완료했고, 긴 회의의 최대 동시비용 예약이 잔액에 걸려 무효였다(30 HTTP 성공·24전송 전 거절, 실비$0.023826090). 다음 회차는 제품 정책·공유 상한16·입력을 유지하고 실험 HTTP 전송만4로 제한했다. 실제33호출·실비$0.023446835,3회의 실패·대체·누락0이며 안건2/5/9개·연결0/3/0개다. 내용 정답 채점이나 제품16전송의 지연 근거로 쓰지 않는다. 두 회차와 제목 비교를 합한 실제103 HTTP 성공의 실비는$0.060212525, 보수적 잔액은$1.18152989다.

새 필터37d39f16로 같은33개 요청을 과금 없는 카세트 모드에서 전체 그래프로 재생했다.3회의 모두 대체·누락0이며, 요청 해시별 개수도 같았다. 실제 출력 비교에서 ES2002d abstract의 끝 ` /` 한 곳만 제거됐고 모든 다른 결과는 동일했다. 결과·비용·무효 원인·소스 지문은 실험 manifest와 `/tmp/app-604-agenda-title-quality/summary-*-result.json`, `summary-replay-comparison.json`에 남긴다.

제목 변경 be676e3b의 새 이미지(1dc6e925)도 고정 server5caa1905와 새 project/DB에서 전체pair100/100·실패/오류/skip0으로 통과했다(273.83초). 주 세션의 읽기 대조는8회의 headline/abstract/안건 제목·요약 원문과 공개 조회, 프로젝트 전체 conflicts8·meetingLinks6·agendaLinks8, APPROVED 끝점/판/근거·저장 agendaID, prior OPEN과 previous32출현, 빈 제목 채움·기존 제목 보존을 확인했다. 이는 이번 서버 담당자의 새 독립 signoff가 아니라 주 세션의 재검증이다. 이미지와 실제 두 변경 파일의 해시도 일치했다. 증거는 `pair-current/`에 보존하며, 이후 구두점 필터까지 포함한 최종 소스의 gate/pair는 별도로 실행한다.

구두점 보완의 독립 tester는 d63b496c에 실제 SDK6개와 필터3행을 추가했다. 저장된 SDK 응답으로 agenda/overview의 꼬리 제거·빈 본문 복구·예산 소진을 확인하며 URL·경로·수치·수식 보존도 대조했다. be676e3b 필터에서는8개 실패, 현재 두 파일은47개 통과다. 실제 import 경로·원본 바이트·종료 코드를 주 세션이 확인했다. Mock의 effort 인자만 읽던 설정 검사2개는6665f61b에서 별도로 삭제했다. 제품 정책·effort는 바꾸지 않았으며 SDK 출력 동작으로 검증했다.


사용자가 실험 범위를 재확인해 이후에는 고정 명제·발화를 로드하는 안건 묶음/제목 확정만 호출했다. 3회의의 명제40/48/218개와 발화150/774/8114개를 그대로 쓰며, 명제 생성·본문·overview·관계·임베딩을 새로 만들지 않는다. 입력 지문은 `bd97e8af`다. 앞선 전체 SUMMARY 확인은 위의 별도 기록으로 남기고 최신 제목 실험/S3 증거에 섞지 않는다.

실제 데이터의 후보4 한 회차는 `회의 운영 및 개인적인 대화`라는 잔여 묶음을 만들었다. 후보5는 서비스/제품 구별과 안건밖 강제묶음 금지를 함께 보완했지만 짧은 RAG 종료가10/5로 흔들려 비채택했다. **후보6(`exp/app-604-agenda-title-quality@2d406835`)**은 후보4의 제목 지시는 유지하고 안건밖 요약을 새 안건으로 모으지 말라는 기존 null 규칙만 명시한다. 짧은 RAG 종료5/5·회의 뒤2/2, 일반업무 두 주제를 보존했고, 실제 데이터3건의 종료/회의 뒤 두 반복에서도 잔여 잡담 안건이 없었다. 비회의 대화 수집 문제는 회의 서비스 안건으로, 설치 완료·보험료 한 줄은 두 반복 모두 null로 돌아갔다. 참여자 감소에 관한 말은 프로그램 현황에 남아 있어 모든 미세 소속이 정답이라는 주장은 하지 않는다.

문제 단계의 전체104호출은 실패·무가격0, 실비$0.139834105이며 기존 누적10USD 원장의 보수적 잔액은$0.92774088이다. 호출 스키마 전부가 SettleOutput임을 요청 원문으로 대조한다. 후보6은 회차 안 사례 상한2의 품질 확인이므로 제품16호출 성능 근거가 아니다. 안건 수를 정답으로 고정하지 않고 실제 목표·소속·조작 과분할을 직접 읽어 판단했다. 사용자 원래 RAG 전사가 없는 재구성 사례 및 동결3회의의 진단이며 통계적 최적성 보장이 아니다. 입력·요청/응답·파싱 후 제목/소속·프롬프트·비용·선택/비채택 근거만 S3 결과 버킷에 보관한다. 인증 헤더와 env, 다른 생성 단계의 산출은 제외한다. 최초 SSO 만료로 실패한 보관은 사용자 재로그인 뒤 완료했다. S3에서 압축 파일을 다시 받아 318파일·104요청/104응답과 내부317파일의 SHA256을 대조했고 요청 스키마 전부가 SettleOutput임을 확인했다. 다른 생성 단계 호출은0이다. 묶음 지문은 `aee65282a1193a06be01c9d6331295eb7eae8a8dfb33284a801a9ba33be7422c`다. 원격 URI는 `s3://heymoa-prod-benchmarks-110080810555/lanes/agendas/runs/app-604-agenda-titles-20261018-v6/agenda-title-evidence.tar.gz`이며 객체4개와 lane 색인1개의 버전·해시 및 독립 readback 결과는 [실험 manifest](https://github.com/team-minswon/heymoa-ai/blob/60eeb1cb62b758cb6ac556835da6a8cd0b1e35db/manifest.json)에 기록한다. 로컬 증거는 `/tmp/app-604-agenda-title-quality/s3-upload-result.json`과 `s3-readback-result.json`에 보존한다.

최종 일반 코드8d7a2305(제품37d39f16)는 Ruff·포맷·mypy·import-linter 모두exit0, pytest4771 passed·1 xfailed(304.40초)다. 이전에 실패했던 채팅 통합10개 통과 뒤 일반 후반 단위와 별도DB pair를 병행했고 두 검사 모두 통과했다. 새 이미지1e4089ec와 고정 server5caa의 fresh DB pair100/100·실패/오류/skip0(264.66초),8회의 주 세션 원문/공개조회 및 실제3파일 해시 대조도 통과했다. 이전5실패의 원인은 확정하지 않는다. 이후 차이는 후보6의 members 설명 두 줄이다. c23a41e7에서 독립 tester가 확정/handoff/프롬프트 활성화 등13파일112개 통과·실패/오류/skip0을 확인했고 주 세션이 XML·로그·소스를 대조했다. Ruff·포맷·mypy·import-linter도 모두exit0이다. 전체 PR 검토는 별도 기록한다.

### 8.4. 주제별 재논의의 시간순 연결

사용자가 확정한 재논의·재검토·상태 확인의 시간 흐름을 반영했다. `8e5d0212`는 중심 논점을 읽고 부수적 도구·진행 보고만으로 다른 업무를 묶지 않는 실측 v5 지시문이다. `bb7fb10a`는 바로 앞 단계·이른 단계를 모두 관련 후보로 읽어 가장 최근의 엄격한 과거 하나를 고른다. 사용하지 않는 이전 안건 인자와 조상 제거를 없앴고, 사슬 끝 검색의 조상 탐색은 유지했다. 새 잠금·계약 필드·DB 변경은 없다.

기존 안건·소속 명제를 고정해 회의마다 실행하고 실제 응답·이유·연결 성분을 직접 읽은 뒤 다음 회의로 진행했다. 새 명제·안건 확정·제목·본문·overview·임베딩 생성은0이다. [실험 manifest](https://github.com/team-minswon/heymoa-ai/blob/dd38114214de70636a0ed0c5fac99981f545eaa7/manifest.json)에 입력·변경 등록·원문·회차별 확인·비용·원격 보관 지문을 기록했다.

| 완료25회의·165안건 진단 | 기존 | 개선 |
|---|---|---|
| 같은 주제 연결 성분 일치 | 14/21 | 19/21 |
| 별개 주제의 오합침 | 0/6 | 0/6 |
| 모델 관련 후보 중 최신 선택 | 92/121 | 123/123 |
| 연결 성분 / 고립 안건 | 68 / 38 | 42 / 17 |
| 회의 안 / 회의 간 연결 | 88 / 9 | 107 / 16 |

양성21·음성6은 사전 지정 진단 중 완료 회의에 등장한 표본이며 독립 정답·전체 정확도가 아니다. 최신 선택은 모델의 관련 집합에 대한 코드 규칙이다. 초반 v1/v2, 재확인의 v4/v5와 선택기 변경을 포함한 적응적 결과이지 고정 v5의 독립 평가가 아니다. 전체 과거 후보를 넣었으므로 제품의 회의 밖 검색 성능을 검증한 것은 아니다. 시간 방향은 제공된 회의·안건 순서를 기준으로 확인했다.

사전등록26회의189안건 중 마지막24안건 회의는 기준4호출 뒤 예산 예약에서 중단됐다. 남은 보수적 추정액$0.12955388이 다음 요청의 최대 추정 비용$0.13253475보다 작았다. 추가36회는 전송 전 거절이며 SDK의 APIConnectionError로 감싸졌을 뿐 provider 실패가 아니다. 두 조건 모두 미완료이고 상태를 진행하지 않았으며 양성10·음성5 진단은 미검증이다. **전체26회의 완료 기준은 미충족**이다. 원래 누적$10 상한을 유지했고 출력 한도를 줄이지 않았다. 현재 연결 실험의 실제 비용은 선행 중단·최종 영수증까지$0.397924700, HTTP164건(성공161·취소/시간 초과3), 전송 전 거절53건이다.

38안건의 같은 v5 응답에서 선택기만 바꾼 무료 대조는 양성8/10→9/10·음성 오합침0/6 유지·최신27/28→28/28이다. 애니메이션 연결과 소비자 조사→디자인 시장성은 누락돼 완료 표본도19/21이다. 복합 안건이 여러 줄기와 겹쳐도 선행 하나만 남기는 한계와 부수 논점 연결 위험을 보존했다. 결과를 모든 회의의 최적성으로 확대하지 않는다.

독립 tester `1058af8d`는 새4개·관련39개 통과, linked-only·미래 허용·묶음 격리 제거의 격리 변이에서 각각4·1·1개 실패를 확인했다. 주 세션은 실제 커밋·원본 복구·XML·종료 코드를 대조했다. 제품 선택기의 무료 응답 재생53조건·4759판정도 통과했고 원래 직접 확인한25개 검증 파일의 해시는 보존했다. 일반 전체는 `1058af8d`에서4776 passed·기존 관계 계약 xfailed1, Ruff·포맷·mypy·import-linter 모두exit0이다.

제품 `bb7fb10a`의 새 이미지`0a0c5ed7`와 고정 server`5caa1905`/이미지`b1a4f458`의 새 DB pair는100/100·실패/오류/skip0이다. 실제 앱·HTTP·DB와 로컬SQS, LLM fixture의 검증이며 실제 모델 의미 품질과 구별한다. 주 세션은8회의 callback 원문/public 요약·APPROVED 끝점/판/근거·agendaID·prior OPEN·previous32출현·빈 제목 채움/기존 제목 보존을 읽기 대조했고, 변경3파일의 실행 이미지 해시도 일치했다. 프로젝트 전체 관계는 conflicts8·meetingLinks6·agendaLinks8이며 previous32는 고유 연결 수가 아니다. 읽기 검증기의 첫 증거 폴더 누락은 제품 실패와 구분해 기록하고 수정 후 재실행했다. 이 결과는 새로운 서버 담당자 독립 signoff가 아니다. 해당 pair 스택·볼륨은 정리했다.

S3 원격 객체4개·lane 색인1개의 버전/해시와 압축 파일 내부780파일·779개 SHA256을 다시 대조했다. 준비 요청217개는 모두 AgendaLinkOutput이며 실제 전송164개와 구별한다. 인증 헤더·env·다른 생성 단계·일반/pair 산출은 제외했다. 압축 지문은`48ebba716f2a1c2d60c355e1cb05f2c5fed7957f8f28879872222d02ab9ac51c`이며 URI·버전은 위 manifest에 보존한다. 로컬 증거는 `/tmp/app-604-agenda-boundary-links/`다. 배포 시 기존 제목 두 지시문과 `meeting/agenda-chain`을 포함한 변경 prompts를 활성화한다. 새 서버 필드는 필요하지 않으며 계약→server→AI→web 순서는 유지한다.

사용자는 마감 단계에서 추가 유료 실험 없이 완료한25회의 검증 범위로 마감하기로 확정했다. 마지막1회의·양성10/음성5 진단과 완료 표본의 누락 사례는 미검증·한계로 보존한다. 위의 전체26회의 미완료 기록은 사실대로 유지하며 검증 완료로 바꾸지 않는다.

### 비교 실험의 최종 선택

안건 연결은 3개/medium, 같은 회의는 후보 4개·묶음 12개/medium, 이전 회의는 후보 12개·표면 .1·의미 .3/medium과 기존 후보 지시문을 유지한다. 안건 연결의 세 대안은 정답 감소 또는 오탐 증가로 비채택했다. 같은 회의의 확정 의미 기준 실행은 강한 쌍 9/10·종류 2/2였지만, 8개/6개 대안은 최대 동시 비용 예약으로 중단돼 품질·지연 비교가 성립하지 않았다. 이를 대안의 품질 저하로 쓰지 않는다.

이전 회의 후보 지시문 보완은 같은 16호출 조정27회의에서 강한 정답 2/6→4/6, 약한 오탐 3→2였으나 별도 모델 선택용9회의의 반복 확인에서 비채택했다. 실제 임베딩을 포함한 B–C–C–B의 강한 정답은 2/3·2/3·1/3·2/3, 강한 오탐은 모두0, 약한 오탐은 2·2·2·3이다. 두 번째 C의 정답 감소가 사전등록한 거절 조건에 해당한다. 이 확인만 호출 상한8의 품질 전용 실험이며 제품16호출의 성능 근거로 쓰지 않는다. low 두 회차도 공통 medium 분기의 시간 초과로 무효여서 low 품질 저하로 단정하지 않는다. 원시 결과·실패·정답 정정은 `~/heymoa-experiments/final-summary/transfer`와 `exp/app-604-transfer`의 manifest에 보존한다. 작은 표본의 유지 결정이며 통계적 최적성 보장이 아니다.

SUMMARY 전용 제목 변환과 실패 재시도를 고친 뒤 `227486e7`의 실제 전체 그래프로 같은 대표3회의를 다시 실행했다(`summary-native-representatives-r3`). 31호출·실비 $0.02744057, 회의별 32.38·58.93·59.58초이며 실패·대체·해석 누락은0이다. 안건은 3·4·7개, 연결은 1·4·2개이며 실제 한국어 본문도 직접 읽었다. 이는 내용 정답 채점이나 실서버 검증이 아니며 회차마다 안건 수가 달라 이전 실행 대비 속도 개선을 주장하지 않는다. 당시 누적 승인 $10에서 확인된 추정 비용 $8.30120124와 과거 미상 호출의 최대 상한 $0.39719610을 차감한 보수적 잔액은 $1.30160266이었다. 이후 사용자가 제목 개선 실험을 지시해 같은 원장·누적 상한 안에서 §8.3을 추가했다.

### 검증 기록

- 프로젝트 관계 benchmark를 현재 승인 후보→조건 검증 그래프로 전환했다. 카세트 녹음·재생은 같고, 녹음 누락은 실패로 남는다. 옛 정답은 새 `links`에 미적용이며 옛 의미 판정기로 보내지 않는다. 관련 benchmark 73 passed, Ruff와 대상 mypy exit 0이다. 퇴역 호출을 되읽던 테스트 3개는 제거하고 실제 SDK·그래프·카세트 경로로 확인했다.
- 퇴역한 프로젝트 관계 생성기를 호출하던 옛 유료 정밀도·재현율 검사는 제거한다. 입력·옛 정답 파일과 후보 검색 검사는 유지하며, 옛 수치를 현재 정의의 기준선으로 쓰지 않는다. 새 품질 선정은 7.1의 현재 제품 비교 실험으로 확인한다.
- 옛 프로젝트 관계의 생성 port·호출·정책·프롬프트·출력 변환·초안 선별을 제거했다. 보관 결과 DTO·역직렬화·callback과 과거 benchmark 결과 독자는 유지한다. 호출 퇴역 관련 712 passed, 출력·옛 callback 호환 217 passed, 초안 정리 뒤 단위·SDK 364 passed이며 전체 Ruff와 mypy(1327개 파일)가 exit 0이다. 최종 변경 SHA의 독립 tester와 전문 검증은 이어서 확인한다.
- 후속 독립 tester는 `dfd64b8e`를 검증하고 `54d2971`에 테스트 5개·142줄을 추가했다. 후보/검증의 전체·부분 실패와 다음 케이스 진행, APPROVED 개정판 보존을 실제 SDK·HTTP 대역으로 확인했다. 실패를 성공으로 바꾸면 4 failed, 순회를 끊으면 2 failed, 정상 links를 버리면 2 failed, 개정판을 1로 덮으면 1 failed다. 각 임시 결함을 복구한 실제 diff와 종료 코드를 대조했다.
- 짝 모델의 영벡터를 유효한 단위 벡터로 고쳤다(`8ab960f5`). 임시 카세트와 로컬 HTTP 대역으로 재실험 실행기 세 개가 끝까지 동작한다. 같은 회의 1회·이전 회의 1회·안건 2회에서 로컬 HTTP는 각각 1·18·3건, 실패 0건이다. 수정 전 이전 회의 실행은 무효 벡터 42건으로 실패했다. 이 결과는 실서버 왕복이나 모델 품질·속도 비교가 아니며 외부 호출은 0건이다.
- 사용자가 누적 $10 상한으로 실험·개선을 승인했다. 실험 회차는 한 프로세스에서 순차 실행하며 불필요하게 추가했던 파일 잠금은 제거했다. 진행 중인 모델 호출의 최대 추정 비용 예약과 공유 호출 제한만 유지한다. 모델 요청의 출력 한도는 바꾸지 않는다.
- 운영 임베딩은 686개 본문·3호출·실비 $0.0004322로 기록했다. 같은 회의의 최초 정상 기준 실행은 50회의·133호출·실비 $0.18944615·실패 0건이다. 조건 선택용 30회의에서 후보 4개는 재검토한 강한 쌍 10/13, 후보 8개는 11/13이며, 명확한 종류 일치는 각각 4/10·5/10이다. 기준의 단순 취소 3쌍이 SUPERSEDES로 나와 지침 보완 실험을 진행한다. 원문 41쌍의 재검토는 주 세션의 판정이며 독립 두 계열 재주석으로 부르지 않는다. 최종 확인용 묶음의 점수는 조건 선택에 사용하지 않는다.
- 로컬 server 이미지 `sha256:f73c51d4894b8da56e1bdb14823a09cbc82e97d97c5aa69088d35a878503429f`의 JAR을 꺼내 확인했다. `MeetingSummaryResultRequest`에 `getAbstract`·`getAgendaLinks`가 없어 APP-1151 변경을 포함한 짝 이미지가 아니다. 서버를 기동하지 않았고 임시 컨테이너는 삭제했다. Linear의 APP-1151도 Todo다.
- 독립 사전 검토의 제목 소유권·공유 상한 대기·퇴역 재생 소비자 지적을 수정했다. 후속 tester가 새 확정 제목의 필터 누락도 재현해 모델 출력 경계에서 수정했다. 저장 제목의 되풀이와 새 제목을 구별하며, 필터 뒤 빈 제목은 단위 실패로 남긴다. `07587730`의 실제 SDK·task 소유권 검사 13개를 포함해 관련 514개가 통과했다. 대기·중첩·task 간 소유권·취소 반환·모델 없는 경로·저장 제목·전체 기한·모델 제목 경계의 임시 결함 8회가 각각 실패했고 제품 소스 복구를 대조했다. 정식 PR 전체 리뷰와 최종 전문 검증은 아직 별도다.

| 범위 | 실제 결과 | 검출 근거·제한 |
|---|---|---|
| 독립 tester의 SDK·새 회귀·출력 경계 | 45 passed, exit 0 | 수정 전 관계 누락 5 failed/1 passed, 안건 누락 3 failed/1 passed |
| 관련 단위·통합과 전용 DB 재사용 | 992 passed, exit 0 | 같은 DB URL의 두 회차에서 DB 검사는 통과했다. 첫 전체 회차의 대역/ID 단언 2개는 바로잡았다 |
| 재시도 응답 토큰 합산 | 정상 200/80/40, exit 0 | 파싱 성공 뒤로 기록을 옮기면 100/40/20으로 줄어 exit 1. finally 복구 뒤 통과 |
| 후속 독립 tester | benchmark 78 passed, 호환·서비스 416 passed, exit 0 | `54d2971`, 새 5개·142줄. 과금 eval·실서버 pair 제외 |
| 전체 기본 pytest, APP-604 계약 기준 | 4754 passed, 1 xfailed, 1633 deselected, exit 0 | `cd3d441b`에서 `DOCS_CONTRACT_REF=origin/docs/app-604/final-summary REQUIRE_CONTRACT_TESTS=1 uv run pytest`, 274.25초. SUMMARY 전용 제목 변환·공용 경로 보존·재시도 측정 수정까지 포함한다 |
| 계약 대조 | 8 passed, exit 0 | 기본 origin/main에서는 새 abstract의 minLength 차이 1건이 실패한다. 계약 브랜치를 main에 반영하기 전까지 해소된 것으로 쓰지 않는다 |
| 전체 Ruff·포맷·타입·의존 | 모두 exit 0 | `cd3d441b`, 1368개 포맷 확인, mypy 1333개 파일, import 계약 12 kept/0 broken |
| 최종 독립 리뷰 | 최신 전체 범위 P1·P2 0건 | `a2f75416..d0fe772b`, 새 Claude CLI·읽기 전용·전체 제품 diff. 형식 실패 뒤 같은 전체 범위 재시도82.67초·exit0·is_error=false다. 영어 제목 필터의 반려 수용과 P3는 [review.md](review.md)에 기록한다 |
| 계약 main·실서버 pair | 실제 pair100/100 통과·계약 main 대기 | 최신 실행·재시도·미검증 범위는 §8.2에 기록한다. [#274](https://github.com/team-minswon/heymoa-ai/pull/274)는 Draft이며 계약 main 반영과 최신 HEAD 전체 검토를 병합 전 대조한다 |

## 마지막 관문

마감 준비의 최신 dev 기준은 별도 `feat/app-604/finalize-dev @ 65413b35`다. 기존2e2c0ed5 검증 트리와 PR274를 보존했다. PRO/dev APP-924의 동일 tree를 확인해 중복 rebase를 건너뛰고 나머지137커밋을 모두 같은 patch로 옮겼다. 기존 소스 대비 차이는 dev의 로그/지표 두 변경뿐이다. 새 전체4782 passed·기존 계약 xfailed1과 정적 검사 전문이 통과했고 [회차7 전체 검토](review.md)의 P1·P2는0이다. 새 AMD64 로컬 pair 이미지의567파일은 소스와 같으며 운영 ARM64 이미지와 구별한다. 근거는 `/tmp/app-1151-pair/ai-finalize-dev/`에 보존한다.

사용자가 이후 실제 모델 pair와 배포까지 요청했다. 실행 소유권은 `/tmp/app-finalization/pair-agreement.md`와 `paid-pair-deploy-plan.md`에서 AI compose/runner·서버 독립 저장/조회·Web 실제 화면/PDF로 합의했다. 비용 상한·배포 환경 답변과 새 서버 고정 이미지/시작 신호가 아직 없으므로 유료 호출·스택·병합·배포·이슈 종료는 실행하지 않는다. fixture/실제 모델 결과와 비용, 배포 smoke 비용을 구분한다. 기존 연결 실험은 사용자 확정25회의 검증 범위와 미검증 한계를 유지한다.

세션이 모든 단계 diff를 직접 검토한 뒤 `.agents/README.md`와 tester 역할·구현 skill의 tests.md를 읽고 독립 tester를 호출한다. 미커밋 변경과 실제 대상 SHA를 대조한다. tester는 실패·경계 테스트 및 검증 표를 내고 유료 eval을 실행하지 않는다.

그 뒤 레지스트리 검증 전문 `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`와 `uv run ruff format --check .`를 실행한다. 계약 대조는 `DOCS_CONTRACT_REF=origin/docs/app-604/final-summary REQUIRE_CONTRACT_TESTS=1`로 건너뛰지 않고 실행한다. `uv run pytest -m "pair and not eval"`는 `PAIR_SERVER_IMAGE`로 선택한 APP-1151 고정 이미지로 저장·조회까지 확인한다. 이미지·상대 구현이 없어 못 돌면 미실행으로 남기고 마감하지 않는다.

기존 T1~T4의 실험 입력·정답·manifest·결과를 비교 근거로 보존한다. 7.1의 변경 구성 비교 실험을 완료하고 선택한 정책의 품질·지연·실비·한계를 기록한다. 이관 코드의 출력·실패 격리·병렬 실행도 확인한다. 과금 실행은 승인한 누적 상한을 넘겨 진행하지 않는다. 검사 넷과 diff 직접 검토 뒤 아티팩트를 커밋하고 APP → PRO PR을 연 뒤 독립 리뷰한다. APP-1151 이미지가 아직 없으면 그 사실을 draft PR에 명시하고 검토를 진행하되, 실서버 짝 검증 전에는 병합·배포·이슈 마감을 하지 않는다. 배포는 계약→APP-1151 server→AI→APP-1152 web→옛 칸 제거 순서를 지킨다.

## 안 하는 것

server·web 코드는 이 이슈에서 수정하지 않는다. 확정한 파급 변경은 APP-1151·APP-1152 본문에 반영한다. 실시간 관계·프로젝트 상태 투영·community·그래프 통합·실험 코드 병합은 하지 않는다. diff 직접 검토 없이 다음 구현 단계로 넘어가지 않는다.
