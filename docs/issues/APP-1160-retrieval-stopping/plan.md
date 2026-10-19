# 답변 가능성 판단과 탐색 종료 — 구현 순서

- 이슈: [APP-1160](https://linear.app/minswon/issue/APP-1160)
- spec: docs `docs/app-1160/retrieval-stopping:projects/PRO-56-인앱-에이전트-도구와-컨텍스트/spec/APP-1160/spec.md` @ `d5b5672`
- server 계약: 단계34까지 docs `docs/app-1159/agent-connected-queries @ ee5a8ca`의 생성 미러와 원본 server `4e89df87`을 사용한다. 단계36은 사용자 전달 준비본 server `b7524e19`, docs `docs/app-1159/merge-ready @ 1b996a43`의 생성 계약을 소비한다. 준비본은 미병합이며 검증 근거를 이전 서버와 구분한다. APP-1159 선배포 뒤 v2를 사용하며 404·권한 거절을 v1로 자동 우회하지 않는다.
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
| v2 업무 조회 | 기존 `AgentApi.read`와 `heymoa/reads.py`의 모든 호출자 | 내부 읽기는 이미 요청자·턴을 보내고 JSON 결과를 그대로 전달한다. 할 일 도구는 아직 v1 경로이고 페이지 입력이 없다. 공용 어댑터·승인·가드는 바꾸지 않고 기존 도구를 확장한다. |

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
| `src/heymoa/infrastructure/tools/heymoa/reads.py` | 할 일 검색은 v1이며 페이지 입력 없음 | 기존 TaskSearchArgs·PARAMS·ReadOp에서 v2 경로·limit·커서 입력과 결과 해석 안내를 제공. JSON의 전체 수·상태별 수·다음 위치를 그대로 보존 |
| `tests/unit/infrastructure/tools/test_heymoa_reads.py` | 요청 경로·조건만 확인 | 다음 페이지의 조건/한도 유지, 날짜 없는 커서, 서버 응답의 전체 수·위치 보존과 한도 음성 사례 |
| `benchmarks/chat/runtime/doubles.py` | v1 업무 읽기 대역 | v2의 계약 모양인 빈 페이지 응답을 추가. 기록된 실제 요청·응답은 변형하지 않음 |
| `src/heymoa/application/policies/chat.py`와 `heymoa/reads.py` | 업무 읽기는 탐색/provider에만 바인딩 | 기존 업무 읽기 bundle 이름을 application 정책에 두고 오케스트레이터 직접 도구에 재사용. 도구·권한·provider 쓰기 목록은 추가하지 않음 |

새 도구 묶음·클래스·port·정책·마이그레이션은 없다. 기존 업무 읽기 묶음 이름의 소유만 application으로 옮긴다. 지문·조회 버전·락·조회 원장·공통 원문 전처리·턴 간 캐시는 추가하지 않는다. 읽기 실패·예산 종료는 기존 결과로 전달하고 새로운 재시도나 강제 종료 계층을 만들지 않는다.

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

### 4. 할 일 조건 조회의 v2 페이지 소비

- 기존 `workspace_search_tasks`의 업무 필터를 유지하고 APP-1159 v2 경로로 보낸다. 요청 한도와 서버가 돌려준 할 일·기한 위치를 다음 요청에 전달한다. 한도는 server 설정의 최대값으로 재검증하며 AI에 같은 상한이나 초기 기본값을 복제하지 않는다.
- 결과는 기존 JSON 전달을 재사용해 전체 수·상태별 수·hasMore·nextDue·nextTaskId를 보존한다. 새 응답 검증 서비스·페이지 원장·자동 전건 로더는 만들지 않는다. 전체 수 질문과 목록 전건 질문을 구분하고 다음 페이지는 같은 필터로 읽도록 도구 설명에 적는다.
- 전파: 기존 원본 ID/번호 해석과 `AgentApi` 가드를 재사용한다. 현재 provider·workspace 탐색 양쪽의 같은 도구가 바뀐다. 직접 오케스트레이터 노출과 나머지 v2 도구는 이 단계의 완료로 세지 않는다.
- 검증: `uv run pytest tests/unit/infrastructure/tools/test_heymoa_reads.py tests/unit/infrastructure/server/test_agent_api.py -m 'not eval and not integration and not e2e and not benchmark and not pair'`; 대역 계약 검사는 기존 `DOCS_CONTRACT_REF=origin/docs/app-1159/agent-connected-queries REQUIRE_CONTRACT_TESTS=1`로 `uv run pytest tests/unit/benchmarks/chat/test_doubles.py -m 'benchmark and not eval'`을 실행한다. 미병합 v2가 없는 main 대조 실패를 숨기지 않고 APP-1159 ref와 구분한다. 최종 이미지로 pair의 업무 조회를 실제 서버와 왕복한다.
- 되돌리기: 이 커밋을 revert한다. 새 원본 쓰기는 없으며 다른 v1 읽기와 쓰기 경로는 유지한다.

### 5. 단순 업무 조회의 직접 실행

- 기존 업무 읽기 bundle을 오케스트레이터에 직접 바인딩한다. 새 bundle·라우터·질문 분류기·옵션을 만들지 않고 단순 담당/기한/상태 조회와 알려진 대상 읽기는 직접 실행한다. 복합 대조·여러 단계 탐색에는 workspace_explore를 유지한다.
- `application/policies/chat.py`가 직접 읽기 범위를 소유하고 도구 registry는 같은 bundle 이름을 가져간다. profile별 도구 차이는 만들지 않는다. `chat/base`의 무조건 workspace 위임 안내를 실제 직접/탐색 책임과 맞춘다.
- 검증: 실제 그래프에서 업무 도구→server v2→최종 모델로 이어지고 handoff 없이 결과가 다음 모델 입력에 들어가는 회귀, 기존 탐색·계획·승인 회귀를 실행한다. 대본으로 실제 모델의 도구 선택을 입증하지 않고 이 SHA의 선택·호출 계측은 실험 패인에 맡긴다.
- pair 호출자 `test_pro56_coverage.py`의 S3/S4는 단순 업무·정리 현황을 직접 읽도록 대역 시나리오를 맞춘다. 이전 시나리오는 위임 뒤 오케스트레이터에도 같은 읽기를 명령하므로, 직접 바인딩 추가 후 두 호출이 난 것을 모델 행동의 증거로 쓰지 않는다. 한 번의 실제 조회 카드·원본 결과·턴 종료를 확인하며 복합 위임은 독립 그래프 검사로 보존한다.
- 되돌리기: 이 단계의 바인딩·지시문 커밋만 revert한다. 기존 도구와 탐색/provider는 그대로 있으므로 원본·쓰기 계약에 복구 작업이 없다.

### 6. 실제 실패·빈 검색 안내와 보고의 의미 일치

- 재현은 실험 패인 `parallel-eval-02/implementation-findings.md`의 d05(context503 뒤 같은 요약·표현 변경 검색), d07(검색 실패를 findings.certainty=not_found로 보고), d17(코드를 얻은 뒤 요청하지 않은 관계·이력 조회)이다. 보고의 의미 오류와 최종 답·fixture 오류를 분리한다.
- `tools/{notes,transcripts,proposals,agendas}.py`의 원본 일시 실패 안내와 `rendering/project_knowledge.py`의 UNAVAILABLE, `tools/project_knowledge.py`의 미완료 목록 안내에서 Agent 재시도를 권하지 않는다. 기존 오류 코드·실패 artifact·HTTP 재시도·권한/승인 판 복구는 유지한다. `rendering/transcripts.py`의 빈 검색 안내와 도구 설명은 동의어 재검색을 의무로 두지 않고 구체적인 미확인 단서가 있을 때만 계속하도록 맞춘다.
- `explorers/report.py`는 기존 certainty의 설명과 findings/missing 작성 기준을 구체화한다. 읽기 실패는 not_found가 아니며, 실패한 하위 질문은 missing에 원인을 남기고 확인한 사실이 없으면 findings를 비운다. 새 enum·의미 판정기·검증 계층은 만들지 않는다.
- `prompts.yml`의 회의·지식 탐색은 목록/후보에 필요한 사실이 있으면 그대로 보고하고, 묻지 않은 상세·원인·이력/관계 확인을 추가하지 않도록 단계4~5를 질문에 필요한 조건으로 좁힌다. 사용자의 명시적 전체/이력/근거 요청은 보존한다.
- 검증: 기존 tools·rendering·chatbot 회귀와 report의 빈 발견/부분 근거 전달을 실행한다. 문구 존재 검사로 실제 모델 종료·certainty 선택을 입증하지 않는다. 후보 SHA와 변경 지점을 실험 패인에 전달해 기존 d05/d07/d17과 양성·전건 경계를 후속 비교한다. 추가 유료 실행은 이 개발 단계에서 시작하지 않는다.
- 되돌리기: 이 안내·schema 설명 커밋만 revert한다. 도구 실행·출력 필드·판/권한 가드·저장은 바뀌지 않는다.

### 6-1. 검색 일부 실패의 전달

- tester가 두 질의 모두 정상 0건인 결과와 한 질의 실패+다른 질의 정상 0건의 ToolResult 전체가 같음을 실제 전사 도구로 재현했다. 안내 정정과 별개의 기존 결함이며 부분 실패를 정상 미발견으로 해석하지 않도록 수정한다.
- `tools/search_args.py`의 기존 gather_queries는 살아남은 결과와 일부 질의 실패 안내를 함께 반환한다. 전부 실패·예상 밖 예외·취소의 전파는 유지한다. 새 DTO·오류 분류기·상태 필드는 만들지 않는다.
- 호출자 `tools/{transcripts,proposals,agendas}.py` 세 곳은 정상 결과를 계속 보존하고 빈 결과와 양성 결과 모두에 기존 ToolResult.notice로 부분 실패를 전달한다. 각 도구의 빈 검색/색인 부재 안내도 다른 도구를 무조건 순회하도록 권하지 않고, 구체적 미확인 대상과 사용자의 자료 범위가 있을 때만 대체 자료를 읽게 맞춘다.
- 검증: 두 질의 정상0/일부실패+0/일부실패+양성/전부실패·예상밖 예외의 실제 도구 결과와 보고 전달을 확인한다. 공통 gather의 안내를 제거하면 새 단언이 실패하는지 확인하고 독립 tester가 세 호출자를 대조한다. 실제 모델 의미 판단은 후속 실험이며 새 유료 실행은 시작하지 않는다.
- 되돌리기: 공통 반환값과 세 호출자를 함께 revert한다. 검색 순위·권한/범위·HTTP 재시도는 바뀌지 않는다.

### 7. 턴 안 도구와 위임의 순차 실행

- `tool_output.py`에 기존 ToolNode를 호출 순서대로 기다리는 조립 함수 하나를 둔다. ToolCallWithContext로 원래 state/runtime을 넘겨 현재 오류 격리·승인·쓰기를 보호하는 wrapper를 그대로 실행한다. 결과의 ToolMessage와 Command는 기존 형식으로 전달한다. ToolNode의 private 메서드를 재정의하거나 락/큐/저장소를 만들지 않는다.
- 직접·탐색·provider 세 도구 노드에서 같은 함수를 사용한다. `session.py`의 기존 RunnableConfig max_concurrency=1로 Send 갈래도 순서대로 실행한다. `profiles.yml`은 기존 읽기/plan 동시 상한을 각각1로 낮춘다. 턴끼리는 기다리게 하지 않는다.
- 검증: 도구 시작/종료 순서, 첫 호출 실패 후 다음 호출, 같은 응답의 중복 호출, 취소 뒤 다음 호출 미실행, 기존 쓰기 승인/거절/재개·Command 전달과 여러 턴의 독립 실행을 확인한다. 단순 설정값 검사는 쓰지 않는다. context7와 설치된 ToolNode의 async gather·state/runtime 전달을 대조했다.
- 이 단계가 끝나도 전체 회귀/pair를 매번 반복하지 않는다. 모듈 회귀·독립 tester 뒤 다음 v2 모듈을 구현하고 최종 후보에서 전체 검사와 pair를 수행한다. 실험 pane은 보존 source에서 계속 비교한다.
- 되돌리기: 세 노드의 조립·graph 설정·기존 정책값을 함께 revert한다. 외부 API·승인 기록·데이터 저장은 바뀌지 않는다.

### 8. 회의 안건·원본 명제·전사 페이지의 직접 읽기

- 계약은 fetch한 docs origin/main(64b50a7c)과 합의된 APP1159 ee5a8ca를 구분한다. 새 경로는 후자의 `/internal/v2/notes/{noteId}/query/`만 사용한다. v1 fallback은 만들지 않는다.
- 기존 `heymoa/reads.py`의 ReadOp/build_read를 재사용한다. 새 `heymoa/query_reads.py`는 안건 목록/단건, 원본 명제 목록/단건+근거·안건의 독립 페이지, 고정 throughSequence 전사 페이지의 인자와 선언만 둔다. 전체 피드 조회나 전사 자동 이어 읽기는 하지 않는다.
- 도구 인자는 기존 note 번호/ID를 풀고 agenda/proposal ID를 경로에 넣는다. D 번호는 기존 ProposalHandle로 원본 note/proposal을 되돌린다. 서버가 보내는 모든 응답 필드를 보존하며 hasMore·다음 위치를 본문보다 먼저 싣는다. revision/afterCitationId와 afterProposalId/afterRevision, afterSequence/throughSequence의 필수 짝은 입력 경계에서 확인한다.
- 기존 READS와 별도로 회의 읽기 bundle을 카탈로그에 선언한다. 직접 읽기·회의 탐색·workspace 탐색에서 사용하며 외부 provider 쓰기 허용 범위는 늘리지 않는다. 알려진 ID는 직접 읽고, 일반 요약은 저장 요약/안건 우선, 전체 전사는 명시 요청일 때만 이 도구로 읽도록 설명한다.
- 검증: 실제 ToolNode→AgentApi→MockTransport에서 필터/limit/위치 쌍, D와 알려진 ID, 403/409/503의 실패 보존, 전사 경계 유지, 빈 중간 페이지와 근거·안건 독립 위치를 대조한다. 원문에 화자/user/guest/participant를 그대로 보존하며 과거 화자 고정을 약속하지 않는다. 이후 독립 tester와 최종 pair로 확인한다.
- 되돌리기: 새 선언·공용 인자 연결·bundle 노출을 함께 revert한다. 기존 검색/회의 분석 소비자와 저장소는 바뀌지 않는다.

### 9. 원 질문을 넘는 위임과 missing의 범위 확장 방지

- 실제 df38 d17에서 root가 코드 값 질문의 goal에 미요청 선정 근거를 추가했다. 탐색은 마지막 페이지/현재 값 확보 뒤에도 그 근거를 찾으려 추가4회 조회했고 missing까지 만들었다. 탐색 도구의 중복 문제가 아니라 위임 단계의 질문 확장이므로 호출 횟수 차단기를 추가하지 않는다.
- `prompts.yml`의 root·세 탐색·재탐색은 원 질문의 답 항목을 먼저 정하고 goal/자료의 빈 칸으로 질문을 늘리지 않도록 한다. 값과 현재 상태를 얻었으면 그 결과로 끝내고, 전체 목록 요청은 목록 끝을 확인하되 상세·근거·관계 전건 요청으로 바꾸지 않는다. 담당만 묻는 예시에서 기한을 추가한 goal도 바로잡는다.
- `tools/explorers.py`의 goal, `tools/plan.py`의 goal, `explorers/report.py`의 missing 설명을 같은 기준으로 정정한다. 필드/DTO·보고 파서·락·검증 계층은 늘리지 않는다.
- 검증: 기존 위임·계획·보고·prompt 렌더 회귀. 문구 포함 단언만으로 행동 개선을 주장하지 않는다. 실험 pane에 보존 후보 SHA를 주고 d17 동일 입력 반복과 관계/근거를 실제 요청한 양성 사례를 함께 비교한다.
- 되돌리기: 지시문/schema 설명만 revert한다. 도구 실행과 응답 필드는 동일하다.

### 10. 검색 질의의 순차 실행과 실패 범위 식별

- 실험 partial-zero는 일부 실패 사실은 전달하지만 어느 질의인지 구분하지 못했다. 기존 `search_args.py:gather_queries`의 awaitable 일괄 생성을 `run_queries(queries, search)`의 순차 호출로 바꾼다. 세 호출자 전사·명제·안건은 같은 질의 순서와 검색 함수를 넘긴다.
- 성공 결과와 실패 안내의 기존 2값 반환은 유지한다. 안내에는 실패한 실행 순서와 질의를 구분해 적는다. 전부 실패하면 첫 도메인 실패를 올리고, 예상밖 예외/취소는 즉시 전파해 이후 질의를 시작하지 않는다. 사전에 coroutine/task를 만들지 않으므로 미실행 coroutine을 정리하는 계층이 필요 없다.
- 검증: 실제 시작/종료 순서, 1·3번째 실패와 2번째 결과 보존, 실패 질의 식별, 전부실패·결함·취소 전파와 후속 미실행. 기존 세 도구의 빈/양성 일부 실패 notice 회귀도 유지한다. 새 오류 DTO·재시도·저장·마스킹은 만들지 않는다.
- 되돌리기: helper와 세 호출자를 함께 revert한다. 검색 순위/RRF/후보 수는 바뀌지 않는다.

### 11. 초기 지도와 회의 요약의 전사 적재 분리

- 초기 TurnMap과 meeting_summary가 `ContextSource.note`의 전체 전사를 내부 적재하는 경로를 분리한다. ContextSource에 `read_summary(note_id, turn)`만 추가하고, 기존 TurnScopedContext의 턴 수명 안에서 같은 요약을 한 번 읽는다. 새 전역 캐시·락·원장·sourceVersion은 없다.
- HttpContextSource는 기존 `/internal/v1/notes/{noteId}/meeting-review/summary` 정본만 읽으며 requestedBy/turnId를 전달한다. 새 wire 모델은 SUMMARY 상태·headline/lead·안건 제목/저장요약/설명/결론/남은 일을 읽어 기존 NoteSummaryDto로 옮긴다. FAILED는 읽기 실패, NOT_AVAILABLE은 요약 없음으로 구분한다. 본문을 다시 생성하지 않는다.
- TurnMap과 meeting_summary는 이미 읽은 workspace 목록의 제목/상태와 이 요약을 결합한다. `note()`로 fallback하지 않는다. 전사 길이를 알기 위해 전사를 읽던 안내는 정적 안내로 바꾸고 빈 액션/결정 절은 생략한다. 기존 전사 검색·원문 열기 소비자는 note/read_lines를 그대로 쓴다.
- ContextSource 대역은 새 읽기를 명시적으로 구현한다. 임의의 기본 구현에서 note를 불러 전사를 다시 적재하지 않는다. 이후 보조 review_digest/recent_transcript의 독립 적재 경로도 별도 단계로 전환해야 일반 요약의 전체 Agent 적재0을 주장할 수 있다.
- 검증: 실제 HTTP에 /context 요청을 허용하지 않고 요약/지도 조립, 상태별 구분·권한/turn 전달·동일 턴 요약 재사용·다음 턴 재조회·취소 정리, 기존 전사 검색 유지. 보조 블록이 남은 중간 후보는 전사0 전체 완료로 표시하지 않는다.
- 되돌리기: port·adapter·호출자·대역을 함께 revert한다. DB 스키마/저장/운영 prompt는 변경하지 않는다.

### 12. 보조 블록의 전사 전건 읽기 제거

- review_digest는 이미 읽은 read_summary와 기존 tidy-status의 unnamedSpeakerCount로 만든다. 화자 수를 세려고 전사를 읽거나 표시 이름으로 지정 여부를 추정하지 않는다. 화자 현황 실패는 요약 부재와 구분해 보조 블록에 표시한다.
- recent_transcript는 v2 transcript의 limit1로 throughSequence를 얻고, 그 경계의 마지막 N개 순번 구간만 한 페이지 읽는다. 전체 전사를 순회하지 않는다. 순번 공백 때문에 N개 발언을 채운다고 약속하지 않는다. 새 wire 모델은 실제 페이지 위치와 현재 화자 이름/라벨만 우리 발언 DTO로 옮긴다.
- ContextSource와 HttpContextSource에 read_unnamed_speaker_count/read_recent_lines를 추가하고, TurnScopedContext는 기존 _bounded 호출함수로 실행한다. 보조 블록 조립도 순차로 기다린다. 미리 생성한 coroutine·새 캐시·락·저장·버전은 만들지 않는다.
- 검증: 실제 HTTP에서 review는 요약+tidy만, recent는 최대2회/최대N+1줄만 적재하고 /context가 없어야 한다. 끝난 회의·회의 중·빈 전사·후반 경계·순번 공백·화자 미지정·하나의 실패에도 다른 회의 보존을 확인한다. 이후 실험 pane이 전체 Agent의 loaded/exposed/HTTP를 재측정한다.
- 되돌리기: 새 port/adapter와 두 보조 블록·대역을 함께 revert한다. 명시적인 전사 검색/원문 열기는 별도 소비자이며 이 단계의 0전사 주장은 요약/지도/review 경로만 뜻한다.

### 13. 승인 지식 목록·직접 근거의 v2 페이지 소비

- `heymoa/knowledge_reads.py`의 선언 두 개를 기존 `project.knowledge` 묶음에 연결한다. 목록은 `workspace_project_knowledge`, 알려진 항목은 `workspace_project_item`으로 구분하고 이전 `project_knowledge_read`는 카탈로그에서 교체한다. 기존 한 홉 도구의 공유 helper는 단계14까지 보존한다.
- 공통 `heymoa/reads.py`에서 K 번호를 같은 프로젝트·승인 버전·revision의 원본 ID로 해석한다. raw ID는 명시한 프로젝트와 함께 받는다. 목록의 다음 위치에는 기존 approvalVersion을 유지한다.
- 응답의 원본 필드는 삭제하지 않는다. 별도 번호표만 붙이고, 관계·근거·출처의 `hasMore/nextAfterId`와 항목 선택판을 긴 본문 앞에 둔다. 근거의 segmentId를 이어 읽기 ID로 대용하지 않는다. 페이지는 한 번만 읽고 자동 재조회·새 캐시·락은 추가하지 않는다.
- 호출자는 카탈로그·root/knowledge 탐색의 기존 bundle·지도/지시문이다. 분석용 ProjectKnowledge port/DTO/renderer의 데이터 처리는 바꾸지 않는다.
- 검증은 실제 ToolNode→AgentApi→HTTP 대역에서 v2 경로·K/ID·승인 판·독립 위치·원본 화자/출처·403/409/503·긴 본문 잘림을 확인한다. 기존 카탈로그/회의 읽기 회귀와 mypy/Ruff를 실행하고 독립 tester에 인계한다. 실제 서버 pair/LLM은 별도 최종 관문이다. 새 정책 상수는 없다.

### 14. 승인 지식·원본 명제의 다중 홉 소비

- `heymoa/graph_reads.py`에서 승인 관계와 회의 원본 관계 조회 두 개를 선언하고 기존 공통 AgentApi/ReadOp를 재사용한다. K/D 번호·원본 ID 배열을 같은 소속으로 해석하며 임의로 3개/8개만 남기지 않는다. 승인 번호는 동일 approvalVersion을 유지한다. 배열은 반복 query parameter로 전달한다.
- 방향·관계 kinds·currentOnly는 경로 조건이고 target 종류/상태/담당/기한/ID는 도달 후 일치 조건이다. `stop_on_target=false`는 관련 전체 수집, true는 첫 목표 종료다. targetItemIds는 DB LIMIT 이전 이웃 필터나 의미 재정렬이 아니다.
- 한 호출에 요청한 홉과 한 페이지만 읽는다. `truncated/stopReason/reachedDepth/relationQueries/matched.../continuations` 전부를 보존하고 긴 본문보다 앞에 싣는다. 이어 읽기는 각 continuation의 시작 ID·커서·remainingHops를 같은 조건으로 보내며 hopOffset은 보고 경로에 누적한다. 마지막 홉 부분 페이지도 remainingHops=1이다(서버4e89df87 정적 회신). 여러 continuation 가운데 하나를 소진했다고 전체 완료로 판단하지 않는다.
- 기존 chat 전용 한 홉·구형 읽기 모듈과 전용 renderer를 제거한다. 분석용 GraphRetriever/ProjectKnowledge port와 순위 서비스는 유지한다. 새 서버 그래프 결과를 의미 순위로 오인하거나 새 reranker를 추가하지 않는다. 순위·후보 검증은 별도 단계다.
- root/knowledge/meetings 지시문과 예시를 새 도구·페이지 절차로 맞춘다. 기존 explorer의 호출수 기반 한 걸음 제한은 전사 hop에만 유지한다. 그래프의 한 페이지를 한 깊이로 세면 고차수 이어 읽기가 조기에 차단되므로 새 그래프는 기존 턴 호출수/시간 예산과 server 홉 상한을 사용한다.
- 검증: 다중 배열 wire·K/D 소속·버전 혼합·분기 continuation·마지막 홉·부분 목표 보존·종료 사유·긴 본문·403/409/503·취소를 HTTP 대역으로 확인한다. 원본 의미·누락 없음과 실제 SQL 비용은 실제 서버 pair/실험에서 별도 확인한다. 새 락·DB·cache·자동 재조회는 없다.

### 15. 회의 목록과 출발 회의의 outgoing 연결 페이지

- `heymoa/meeting_reads.py`의 두 ReadOp를 기존 NOTE_READS_BUNDLE에 연결해 root·meetings·workspace에서 같은 회의 조회를 쓴다. 회의 탐색에 멤버·메일 등 workspace 도구 전체를 추가하지 않는다. 프로젝트의 회의 헤더는 `workspace_project_meetings`, 한 회의에서 나간 연결은 `workspace_meeting_outgoing_links`로 구분한다. 기존 `workspace_meeting_links`의 프로젝트 전체/양방향 응답과 같은 의미로 취급하지 않고 카탈로그에서 교체한다.
- 회의 목록은 startedAt+noteId의 위치를 함께 유지한다. outgoing은 requestId+nextLinkIndex, callback 예산 중단은 nextBeforeCreatedAt+nextBeforeRequestId를 각각 보존한다. 두 종류 위치는 섞지 않으며 빈 검사창도 hasMore/stopReason으로 구분한다.
- 기존 번호표의 source_note 인자를 source_note_id 경로에 연결하고 요청 필드를 명시적으로 mapping한다. 응답의 회의 헤더에 N 번호를 붙이고 source/target의 noteId·proposalId·revision·agendaId·근거 sequence를 그대로 보존한다. 반환된 노트 헤더가 안건 소속 전체라는 추론은 금지한다.
- 같은 회의로 들어오는 연결을 물으면 해당 회의의 outgoing 하나로 없다고 답하지 않는다. 프로젝트 회의 목록에서 질문 기간/범위의 출발 회의를 정하고 필요한 outgoing만 순서대로 읽거나 미확인으로 남긴다. 새 incoming 검색/API는 만들지 않는다.
- schemas/meeting_queries.py는 필수 메타데이터·페이지 위치와 선택용 헤더만 읽고 원본 연결 본문은 재작성하지 않는다. 누락·모순·권한/409/장애는 실패/부분으로 남기며 자동 전건 순회·새 DB/캐시/버전은 없다.
- 검증: 회의 정렬 tie의 두 위치·outgoing과 incoming 의미 구분·callback 재개·같은 위치 재시도·빈창+다음위치·긴 본문·원본 명제/안건 참조·403/409/503·취소를 실제 도구→HTTP 대역으로 확인한다. 독립 tester와 실제 서버 pair는 구분한다. 새 상수/정책은 없다.

### 16. 출력 제어 정보와 본문 배치·잘림 절차의 통합

- 실제 next-graph/clipping-reproduction.json의 50관계·51참조에서 4000자 대부분이 참조표로 채워져 완전한 reason이 0개였던 문제를 반영한다. 제어 metadata 초과 실패(22424409)와 본문 잘림은 다른 경계다. 같은 실행 함수에 조건을 계속 붙이는 대신 출력 배치·행 수·잘림 안내를 `heymoa/read_output.py`로 모은다.
- 그래프는 제어 정보→관계/끝점 본문→참조표 순서로 직렬화한다. 일반 직접 항목의 선택판과 독립 페이지 위치는 앞에 유지한다. 원본 문자열·원본 필드는 보존하며 JSON 키 순서만 바꾼다. 그래프 제어 정보가 예산을 넘으면 기존 명시 실패를 유지한다.
- 본문이 상한에서 잘리면 기존 ToolResult.notice로 그 사실과 절차를 알린다. server의 next 위치는 출력되지 않은 자료도 건너뛰므로, 전체 확인이 필요하면 동일 시작·조건·기존 cursor에서 한도를 줄여 읽는다. 원 질문의 답이 충족됐으면 멈춘다. 단일 본문이 길면 보인 구간만 근거로 삼고 전문 확인으로 말하지 않는다. 자동 재조회·합성 cursor·새 저장/락/마스킹·문장 재작성은 없다.
- 검증: 50관계/51참조 실제 모양에서 첫 완전한 이유 문장이 참조표보다 먼저 노출되는지, 모든 제어 위치 유지, 두 임계값(제어 초과 실패/본문만 큰 부분 출력), 같은 위치의 작은limit 교정, 긴 단일 명제·전사·근거의 notice, caller별 동일출력을 대조한다. 원본 필드 equality와 ledger/도구/schema/정책/prompt 변경 범위를 따로 실험에 넘긴다.

### 17. 요약 자료 제한과 충족 후 종료의 호출자 일치

- source-loading d09/d10에서 루트의 직접 요약·안건 선택과 meetings의 제한 지시가 갈린 관측을 반영한다. 미지원 안건 wire에 영향받은 4쌍은 답 품질 개선 근거로 쓰지 않는다. 안건 자료를 정상 영건으로 만들어 보정하지 않는다.
- `policies/prompts.yml`의 chat/base·chat/scoped·explorers/meetings와 직접 요약/안건 도구 설명을 맞춘다. 알려진 회의의 일반 요약은 저장 요약을 먼저 읽고, 답을 충족하면 종료한다. 「저장 요약만」은 그 자료의 없음/실패도 구분해 보고하고 끝낸다. 일반 요약에 필요한 내용이 없을 때만 안건→관련 명제/발언을 필요한 범위로 내려간다. 명시적 안건 요약·발언·전사 전건 질문은 각 원래 자료 경로를 유지한다.
- 직접 도구와 탐색기의 역할 차이는 유지한다. 사용자의 범위를 정규식으로 판별하는 분기, 자동 재조회, 새로운 hard cap/캐시/락/저장은 추가하지 않는다. 중복된 전사 대체 권고는 삭제한다. 기존 API·도구명·인자·정책은 유지한다.
- 검증은 기존 prompt 렌더·도구명 연결·예시·회의 요약/안건 adapter 회귀로 한정한다. 문장 고정 단언은 추가하지 않는다. 새 archive SHA를 실험 패인에 넘겨 저장 요약 한정/부재/실패·일반 요약 부족·명시적 안건/전사 양성을 분리한다. 실제 LLM의 절차 준수는 별도 검증 전까지 미입증이다.
- 기존 그래프 예시 2개에서 빠진 report_findings 호출도 복구한다. 이유를 확보한 종료와 이어읽기 실패의 부분 보고를 실제 보고 schema로 보이며, 예시 검사 수집 실패를 회피하거나 검사를 완화하지 않는다.

### 18. 회의 목록·연결과 원문 읽기 묶음의 역할 분리

- 단계15에서 회의 목록·연결을 `heymoa.note_reads`에 함께 넣어 workspace 탐색기에 전사·명제 도구 6개가 불필요하게 붙었다. 기존 prompt/tool 연결 검사의 실패를 도구명 나열로 덮지 않고 바인딩을 수정한다.
- application/policies/chat.py에 `MEETING_READS_BUNDLE`을 두고 meeting_reads.py의 회의 목록·outgoing 2개만 옮긴다. profiles.yml의 meetings는 원문+회의 목록·연결, workspace는 업무+회의 목록·연결을 받는다. direct_tools는 두 묶음을 모두 유지하므로 루트의 알려진 ID 읽기 경로는 줄이지 않는다.
- API·도구명·인자·자료/페이지 처리·실행 순서·예산은 유지한다. 새 노드/프레임워크/저장/락은 없다. 검증은 실제 모델 바인딩으로 workspace에 전사·명제 도구가 없고 회의 연결은 실행 가능한지, meetings·루트의 기존 원문/연결 호출이 유지되는지 확인한다. 전체 카탈로그 개수 검사는 추가하지 않는다.

### 19. 명제 검색 후보의 판 전달과 제한 원본 읽기

- `FoundProposalDto`에 기존 색인의 revision을 포함하고 `ProposalSearchDao`의 의미/표면 SELECT에서 함께 읽는다. 새 칼럼·버전 저장·마이그레이션은 없다. AI RRF 순위를 유지하며 원본 조건은 server가 검사한다.
- `tools/proposals.py`의 검색 결과 조립을 `tools/proposal_results.py`로 분리한다. 기존 `ToolDeps.heymoa`/AgentApi로 note별 정렬된 ID·판 배열을 `/internal/v2/notes/{noteId}/query/proposal-candidates`에 순차 전달한다. 이 단계는 기존 search_hits(현재20) 안의 후보만 읽고 회의 변경 피드 전체를 읽지 않는다. RRF 후보50/100과 필터 후 보충은 다음 단계에서 별도 예산으로 확장한다.
- `server/schemas/proposal_candidates.py`에서 원본 명제 판과 후보 묶음의 검사 위치·다음 위치·소진 여부를 읽는다. 본문은 기존 명제 DTO로 옮기며 실제 기존 판을 보낸다. 실패한 회의는 다른 성공 결과와 구분해 남기고 404/403/409/장애를 피드 전건 조회로 우회하지 않는다. 후보 묶음 소진을 전체 검색 소진으로 말하지 않는다.
- 원 질문의 현재 값 검색은 현재 판만 싣는다. `rendering/proposals.py`는 실제 선택판을 표시하며 안 읽은 이력의 변경 횟수를 만들지 않는다. 판 이력·인용을 요구하는 proposal_open은 기존 명시적 경로로 유지한다. 도구 설명·회의/직결 지시문과 값 질문 예시를 이 차이에 맞춘다. 회의별 수집 결과도 원래 후보 순서로 내보낸다.
- benchmark 대역은 기존 proposal_changes 원천이 명시된 회의만 같은 현재 판을 새 wire에 투영한다. 원천이 없는 회의/경로는 조건 오류로 남기고 정상 영건을 만들지 않는다. 구형 피드·실험 기록은 유지한다.
- 검증: 실제 Postgres의 기존 revision 선택, 실제 도구→AgentApi→HTTP 대역에서20개 후보/수천개 비관련 판의 미적재·순위·오래된 판 탈락·혼합 회의 일부 실패·403/409/503·취소·빈 색인의 무조회, 발견 번호의 직접 읽기 연결을 확인한다. 명제 검색의 전체 피드 호출은 실패하도록 둔다. 기존 explicit history·부분검색·prompt/report·benchmark 원천투영 회귀와 독립 tester를 실행한다. pool50/100 보충·실제 LLM·실서버 pair는 이 단계 완료로 대체하지 않는다.

### 20. UseCase별 탐색 맥락의 수명과 의존 결과 전달

- spec의 「선행 결과가 필요한 작업에는 그 결과를 전달한다」를 기존 `Todo.finding`으로 연결한다. 현재 `branches/plan.py`는 `depends_on`으로 실행 순서만 정하고 선행 결과를 다음 탐색에 보내지 않는다. `제출일 확인 → 그 날짜 기준 업무 대조`에서 두 번째 탐색 입력에 첫 결과가 없는 것으로 재현했다.

| UseCase | 전달·유지할 맥락 | 초기화·경계 | 이번 단계 |
|---|---|---|---|
| 독립 조회 | 원 질문·해당 목표·회의 범위와 역할별 참조 | 다른 작업의 원 도구 이력과 발견을 자동 공유하지 않음 | 기존 동작 유지·회귀 확인 |
| 한 탐색 호출의 연속 읽기 | 해당 호출의 모델·도구 결과, 실패, 페이지 위치, 사용 예산 | 새 호출에서 원 이력과 예산을 자동 복원하지 않음 | 기존 동작 유지 |
| 선행 결과를 사용하는 비교·의존 작업 | 선언된 직접 선행 작업의 보고 전체: 발견·근거 번호·확인 범위·missing·종료 판단 | 무관한 완료 작업과 원 도구 이력은 제외. 실패·막힘은 기존 settle이 실행을 차단 | 전달 누락 수정 |
| 다른 탐색기로 재위임 | 이미 확인한 사실·근거와 다음 확인 대상·종료 조건을 현재 목표에 명시 | Agent 이름이 같다는 이유로 이전 세션을 자동 복원하지 않음 | 기존 목표 기반 전달 유지; 구조화된 재개는 별도 실패 재현 후 결정 |
| 외부 작업 승인 재개 | 기존 중단 상태·대기 동작·실제 승인·실행 결과 | 독립된 새 handoff는 메시지·승인 상태 초기화 | 기존 동작 유지; 조회 수정에 포함하지 않음 |
| 다음 사용자 턴·다른 범위 | 대화의 참조와 사용자 의도 | 이전 원문을 현재 원본으로 재생하지 않음. 역할별 장기 저장소를 추가하지 않음 | 범위 밖 |

- `branches/plan.py`의 dispatch는 완료된 직접 의존 작업의 기존 보고를 선언된 `depends_on` 순서로 골라 handoff에 자료로 붙인다. 기존 `rendering/data_tags.fence`를 사용하고 지시문·원 질문·현재 목표와 구분한다. 보고의 부분 확인·실패·미확인 범위를 줄여 쓰거나 확정 사실로 바꾸지 않는다. 독립 작업의 입력은 그대로 유지한다.
- 호출자 범위는 `_send_ready → _handoff → explorer._prep`다. `Todo`·Handoff schema·provider·승인·checkpoint 저장·도구·정책은 바꾸지 않는다. 새 DB·메모리 프레임워크·검증 계층·락·캐시·자동 재조회는 없다. 이 변경을 되돌리면 선행 보고 전달만 제거되며 저장 자료에는 영향이 없다.
- 검증: 실제 그래프와 대본 모델 입력에서 A→B의 근거·missing·종료 판단 전달, 여러 직접 의존의 순서, 독립 작업의 맥락 비공유, 실패 선행 작업의 후속 실행 차단, 자료 태그 경계를 확인한다. 수정 전 코드에서 전달 단언이 실패하는지도 확인한다. `uv run pytest tests/unit/infrastructure/agent/chatbot/test_chat_plan_flow.py tests/unit/infrastructure/agent/chatbot/test_explorers.py tests/unit/application/chatbot/test_chat_plan.py -q`와 Ruff·mypy를 실행하고 독립 tester로 실패 경계를 확인한다. 실제 LLM의 재조회 감소·의존 비교 품질은 별도 실험군으로 인계하며 대본 통과로 대체하지 않는다.

### 21. RRF 후보 풀과 응답 수의 분리·탈락분 보충

- 단계19는 질의마다 `search_hits`까지만 검색하고 RRF 뒤에도 같은 수로 잘라 원본에 보낸다. ed2e1e20의 실제 도구/HTTP 대역에서 앞20개는 현재 원본 조건에 맞지 않고 뒤40개는 유효한 자료를 주면 검색 결과가0개다(`/tmp/app1160-stage21-verification/before.json`). 이는 제한된 후보의 회수 누락이며 전체 자료 부재나 실제 모델의 오답으로 확대하지 않는다.
- 기존 `RenderingLimits`에서 검색 예산을 읽는 패턴을 유지하고 `proposal_candidate_pool`을 `search_hits`와 분리한다. 명제 검색 질의마다 해당 한도로 ID·기존 판만 읽고 기존 RRF의 합산 순서를 같은 후보 풀 한도까지 유지한다. profiles.yml과 테스트 factory에 명시하며 기본50, 비교100은 실험값이다. 최적값이라고 확정하지 않고 새 reranker·질의 확장 모델·검색 재시도는 넣지 않는다. 전사·안건의 후보 수는 바꾸지 않는다.
- 회의가 하나면 `proposal_results.py`는 정렬 후보 풀의 ID·판을 한 번에 전달하고 원본 응답 한도를 별도로 준다. server의 기존 조건 후 LIMIT로 유효 후보를 한 번에 받으며, 본문은 응답 한도까지만 읽는다. 회의가 섞이면 전역 순위 앞에서 남은 응답 수만큼 후보를 고르고 회의별로 순차 조회한다. 탈락하면 같은 정렬 후보 풀의 뒤쪽을 남은 수만큼 확인한다. 한 번 정상 확인한 후보는 재조회하지 않고 응답 수가 차면 종료한다. 풀보다 응답 수가 커도 확보한 후보 안에서만 읽는다. 이번 pool의 끝을 전체 검색 소진으로 보지 않는다. 기존 요청 범위 검사에서 응답 본문 수가 요청 한도를 넘은 경우도 실패로 남긴다.
- 정상 탈락·읽기 실패·부분 검사 경계를 유지한다. 실패·부분 검사된 회의에는 뒤 후보를 넣어 같은 읽기를 반복하지 않으며, 다른 회의의 성공 결과는 보존한다. 일부만 검사된 후보 묶음의 기존 위치·notice를 유지하고 그 자료를 전체 확인했다고 말하지 않는다. 취소·예상 밖 예외는 기존 경계로 전파한다. 전체 피드·원문 전건 우회·새 cursor·캐시·락·버전·원장은 없다.
- 영향 범위는 `application/policies/chat.py`, `policies/profiles.yml`, `tools/proposals.py`, `tools/proposal_results.py`, `tests/factories/policies.py`와 기존 명제 검색 검사다. `ProposalReader`·서버 DTO·검색 SQL·공개 도구 schema·prompt는 유지한다. `render_found` 호출자는 proposals_search 하나이며 pool과 응답 한도를 각각 넘긴다. benchmark는 기존 원천을 쓰고 새 근거·원천을 생성하지 않는다.
- 검증: 앞20탈락/뒤양성, 앞쪽충족 시 뒤미조회, 부분탈락 뒤 남은 수만 보충, 회의가 섞인 전역 순위, 풀50/100과 응답 수 분리, 풀 전부 탈락의 유한 종료, 실패 회의 미반복과 다른 성공 보존, 일부 검사·취소·잘못된 위치를 기존 실제 도구/HTTP 대역에서 확인한다. `uv run pytest tests/unit/infrastructure/tools/test_proposals_search.py tests/unit/infrastructure/tools/test_proposal_candidate_reads.py tests/unit/infrastructure/tools/test_proposal_candidate_boundaries.py -q`와 새 보충 회귀·Ruff·mypy를 실행한다. 수정 전 실패와 후보 수·적재 본문·HTTP를 함께 남긴다. source50/100의 검색 Recall·실제 모델 품질은 별도 군으로 측정한다.
- 되돌리기는 이 단계의 정책·호출자·조립·fixture 커밋을 함께 revert한다. DB·저장 원본·활성 prompt에는 영향이 없다. 검색 축 내부의 병렬 I/O는 별도 감사 대상으로 남기며 이 후보 보충의 순차 HTTP 검증으로 전체 SQL 순차성을 입증했다고 말하지 않는다.

### 22. 검색 축 내부의 순차 실행

- spec의 내부 조회·검색 질의 순차 실행을 `FusedTranscriptReader.find_similar/find_indexed_notes`와 `ProposalSearchDao.find_similar`까지 적용한다. 현재 실제 전사 reader의 양보하는 두 검색 축을 호출하면 최대 동시 실행2로 재현된다(`/tmp/app1160-sequential-lanes/before.json`). 외부 tool 순차 실행과 이 내부 스케줄링은 별개다.
- 기존 `search/unavailable.py`의 `surviving`을 비동기 호출 factory를 순서대로 실행하는 helper로 바꾸고 세 호출자가 재사용한다. 성공한 빈 결과는 유지하며 `SearchUnavailableError`만 해당 축에서 제외한다. 전부 실패한 경우의 기존 오류, 예상 밖 예외와 취소 전파를 유지하며 뒤 축을 시작하지 않는다. coroutine을 미리 생성하지 않는다.
- 검색 SQL·RRF·후보/본문 예산·임베딩·도구·정책·prompt는 유지한다. 독립 요청을 묶는 락·세마포어·캐시·새 버전은 없다. 되돌리기는 helper·세 호출자·관련 검사를 함께 revert한다.
- 검증: `uv run pytest tests/unit/infrastructure/persistence/test_search_fusion.py tests/unit/infrastructure/test_error_mapping.py -q`와 검색 순서·성공 영건·일부/전체 실패·예상 밖 오류·취소·독립 요청 검사를 실행한다. 실제 명제 DAO 통합 검사로 기존 순위/판을 유지하는지도 확인하고 수정 전 순차 단언 실패를 남긴다. 이는 스케줄링 검증이며 실제 SQL 검사량이나 LLM 품질 개선으로 확대하지 않는다.

### 23. 새 지식 조회의 벤치마크 기록과 구조 문서 정합성

- 전체 교차 리뷰66c의 P2 두 건을 수정한다. `benchmarks/chat/run.py`의 기존 `_recorded_name`은 새 `workspace.project_knowledge/project_item`을 각각 기존 dataset의 목록/상세 이름에 대응시킨다. 구형 trace 재생 이름도 유지한다. 새 다중 홉의 도달 후 조건·복수 페이지는 구형 단일 홉과 동등하지 않으므로 같은 이름으로 접지 않는다. 기존 dataset/gold·원시 ToolStarted는 바꾸지 않는다.
- 실제 trace→기존 채점 경로에서 새 상세 호출의 필수 tool 기대와 금지 tool 기대가 모두 작동하는지 검사한다. `uv run pytest tests/unit/benchmarks/chat/test_run.py tests/unit/benchmarks/chat/test_checks.py -m 'benchmark and not eval' -q`와 수정 전 실패를 남긴다. 실행·정답 통과 집계는 별도 실험의 원시 경로를 기준으로 하며 구형 hop 데이터셋의 실행 준비를 자동 승격하지 않는다.
- `docs/design/agent-graphs.md`에서 현재 순차 실행 조립, 직접 의존 보고 전달/호출별 초기화, 도구 묶음, v2 목록·직접 항목·다중 홉과 전사 깊이 상한을 실제 코드에 맞춘다. 문서가 새 동작이나 완전성 보장을 추가하지 않는다. 이번 단계만 revert할 수 있고 제품 저장·API·정책·prompt에는 영향이 없다.
- 리뷰의 후보 위치/서버 상한 추정은 fixed server4e89의 `toCandidatePage`, `GetAgentProposalCandidatesService`, `AgentQueryProperties`와 대조해 판단한다. 실제 발급 위치가 엄격히 증가하고 현재 후보50/실험100이 기존 상한 안임을 확인했으므로 추정만으로 새 보정·검증 계층을 만들지 않는다. 잔여 P3와 판단은 최종 review 기록에 남긴다.

### 24. 웹 검색 보조 읽기의 턴 순서 일치

- 단계22 뒤 같은 턴 읽기를 전수 대조하니 `tools/web.py._participants`가 멤버·손님을 `AgentApi.read`로 gather하여 기존 턴 읽기 한도를 우회했다. 고정786의 실제 대본 그래프→웹 도구→AgentApi→HTTP 대역에서 최대 동시2를 재현했다(`/tmp/app1160-final-verification/web-participants-probe.json`). 실제 웹/LLM 호출이나 기존 이름 확인 정책의 품질 판정은 아니다.
- 회의 자료는 기존 `context.sources.note`로 차례로 읽고, 멤버·손님은 기존 `context.read`를 각각 await한다. 새 공유 락·캐시·정규화·전처리·재시도·예산은 없다. 이름 확인을 못 하면 웹으로 보내지 않는 기존 경계와 취소 전파를 유지한다. 사용자에게 제공한593ffd 검토 patch는 덮어쓰지 않고 후속 diff로 구분한다.
- 검증: `uv run pytest tests/unit/infrastructure/agent/chatbot/test_web_search_tool.py -q`와 실제 HTTP 대역의 순서/최대동시1·실패 뒤 후속미조회/웹미호출·취소·독립 요청 검사를 실행한다. 수정 전 동일 순서 단언 실패를 확인하고 기존 참여자/손님/승인·검색한도 회귀를 유지한다. 되돌리기는 이 파일과 관련 테스트만 revert하며 저장·API·정책·prompt는 바뀌지 않는다.

### 25. 부분 페이지의 남은 범위 전달

- `final-native-01/paid-first-01`의 한 페이지 요청에서 후보는 첫 관계와 이유를 정확히 읽고 추가 페이지도 열지 않았으나, 반환된 continuation의 존재를 보고·답에 명시하지 않았다. 사전 gold의 부분 확인 기준은 PARTIAL로 유지한다. spec의 제한 조회·보고 범위에 따라 읽은 범위와 실제 남은 페이지를 기존 `searched`로 전달한다. “다음 페이지를 읽지 않았다”와 “다음 페이지가 있다”를 구분한다.
- `prompts.yml`의 회의·승인 지식·workspace 보고 절과 `chat/base`·`chat/scoped`의 답변 절에서, 응답에 실제 남은 위치가 있을 때만 그 존재와 읽은 범위를 밝힌다. 명시적으로 한 페이지로 제한한 요청에서는 다음 페이지를 읽거나 요청하지 않은 내용을 `missing`으로 만들지 않는다. 부분 페이지를 전체 부재로 바꾸지 않으며, `DEPTH`만으로 다음 페이지가 있다고 추정하지 않는다. 후보 묶음의 다음 위치와 전역 검색의 끝도 기존 의미대로 유지한다.
- 기존 `ReportOutput.searched` 설명을 같은 의미로 정정한다. 보고 필드·파싱·실행 루프·도구·API·정책·수치·원문은 바꾸지 않는다. 새 검사·페이지 자동조회·후보 보충·장기 메모리·캐시·락은 추가하지 않는다.
- 검증: `uv run pytest tests/unit/infrastructure/agent/chatbot/test_explorer_report.py tests/unit/infrastructure/agent/chatbot/test_explorers.py tests/unit/infrastructure/config/test_explorer_prompts.py -m 'not eval and not integration and not e2e and not benchmark and not pair' -q`와 Ruff/format/mypy를 실행한다. 전달 회귀는 현재 보고 경로의 범위 보존만 입증하며 모델 의미 준수로 세지 않는다. 별도 실험 패인이 같은 첫 페이지 원천·gold로 실제 모델의 남은 페이지 명시, 다음 페이지 미조회, 정상 끝 페이지의 거짓 잔여 미생성을 비교한다. 무응답 mock·단어 존재 검사를 실제 품질 근거로 쓰지 않는다.
- 이 단계의 prompt·schema 설명 커밋을 되돌리면 이전 절차로 복구된다. DB·저장 원본·활성 prompt 변경은 없다. 고차수 known-ID 경로 개선은 별도 무과금 비교를 먼저 확인한 뒤 구체화한다.

### 26. 알려진 두 항목의 좁은 관계 질문 조회

- `final-native-01/known-id-path-01`은 동일한 두 ID의 선정 이유 질문에서 기존 출발 기준 탐색의 실제 HTTP 응답을 재현하고, 대상의 들어오는 직접 관계가 같은 원래 source·target·reason·current를 반환함을 확인했다. 이 원천에서는 관계 페이지 전체를 읽지 않고 필요한 이유를 확인할 수 있다. 이는 실제 도구/HTTP 대역 결과이며 모델의 자율 선택·검색 Recall 개선은 아직 아니다.
- `prompts.yml`의 `explorers/knowledge`와 직접 실행용 `chat/scoped`, `heymoa/graph_reads.py`의 승인 관계 설명에서, 출발·대상 ID가 모두 주어지고 특정 대상의 선정 이유만 묻는 좁은 질문이면 대상의 들어오는 직접 관계를 먼저 확인하도록 안내한다. `items`는 대상, `direction`은 INCOMING, `hops`는 직접 관계, `target_items`는 원래 출발로 두되 요청의 종류·현재/이력·승인 판 조건은 유지한다. 반환 관계의 원래 source→target과 이유가 질문에 맞을 때 종료한다.
- 이 확인에서 일치하지 않았다고 다중 홉 경로도 없다고 답하지 않는다. 명시된 다중 홉·전체 관계·첫 페이지의 범위를 한 항목의 직접 관계로 대체하지 않는다. 역방향도 고차수일 수 있어 한 번에 항상 답이 온다고 약속하지 않으며 필요한 continuation과 읽은 범위는 기존 규칙을 따른다. 직접 상세는 해당 실험의 origins 원천이 미정의여서 비교 근거에서 제외한다. API·검색·DB·정렬·추가 판단 모델·자동 경로 전환 코드는 바꾸지 않는다.
- 검증: `uv run pytest tests/unit/infrastructure/tools/test_graph_query_reads.py tests/unit/infrastructure/tools/test_graph_query_boundaries.py tests/unit/infrastructure/agent/chatbot/test_explorers.py tests/unit/infrastructure/config/test_explorer_prompts.py -m 'not eval and not integration and not e2e and not benchmark and not pair' -q`와 Ruff/format/mypy를 실행한다. 기존 요청 변환·원래 끝점·판·continuation의 전달만 입증하며 문구 존재를 행동 증거로 세지 않는다. 별도 실험 패인이 같은 known-ID 원천·gold에서 자율 도구/방향·정답/이유/HTTP/적재·비용을 비교하고, 명시 전체·다중 홉·첫 페이지 반례의 범위 보존을 함께 확인한다.
- 이 단계의 prompt·도구 설명만 revert하면 기존 경로 선택으로 돌아간다. 자료·저장·활성 prompt에는 영향이 없다. 단순 질문에 reranker를 추가하거나 server의 target 조건을 DB 이웃 필터로 바꾸지 않는다.

### 27. 전사 검색의 원문 읽기 실패 전달

- `tools/transcripts.py::_render`는 회의별 원문을 읽고 후보 줄을 고른다. `_read_note`가 ContextUnavailableError를None으로 바꾸면 `pick_lines`는 기존 색인 조각을 보존하지만, 반환 안내에는 원문 읽기 실패가 빠진다. spec의 읽기 실패·부분 확인 구분에 따라 이 실패 범위를 알린다. e88 이전부터 있던 동작이며 단계25/26의 회귀로 세지 않는다.
- 기존 `_render`에서 원문을 못 읽은 회의 번호를 모아 `ToolResult.notice`에 색인으로 발견했지만 현재 원문·화자는 확인하지 못했다고 표시한다. 조각이 실제 본문에 실렸는지는 주장하지 않는다. 다른 회의의 정상 원문과 기존 검색 일부 실패·출력 잘림 안내를 함께 유지한다. 검색 조각·순위·시간·내용은 바꾸지 않으며 원문 전건 재시도·다른 도구 자동 우회·공통 정규화·새 상태/필드/캐시/검증 계층은 추가하지 않는다. 취소·예상 밖 예외의 기존 전파도 유지한다.
- 영향 범위는 `_render`의 유일 호출자인 transcripts_search와 기존 자료/보고 안내다. `tests/unit/infrastructure/tools/test_transcript_passages.py`에서 실제 StructuredTool을 호출해 색인 발견+원문 실패의 안내, 정상/실패 회의 혼합의 정상 결과 보존, 모두 정상일 때 거짓 실패 없음, 부분 질의 실패와 원문 실패의 동시 보존을 확인한다. 수정 전 `_render`에서 새 실패 범위 단언이 실제 실패하는지도 레포 밖 고정 소스로 대조한다.
- 검증: `uv run pytest tests/unit/infrastructure/tools/test_transcript_passages.py tests/unit/infrastructure/tools/test_scope_boundary.py tests/unit/infrastructure/agent/chatbot/test_explorers.py -m 'not eval and not integration and not e2e and not benchmark and not pair' -q`와 Ruff/format/mypy, 독립 tester를 실행한다. 실제 모델이 실패를 부재/확정 원문으로 오인하는지는 별도 source-failure 실험으로 확인하며 도구 안내 검사를 의미 준수로 확대하지 않는다. 전체 통합검사는 이 단계와 필요한 후속 구현을 묶어 마지막에 실행한다.
- 이 단계의 안내와 회귀 커밋만 revert하면 이전 검색 결과로 복구된다. DB·API·정책·활성 prompt·원본 자료는 변경하지 않는다. e88 실제 모델 비교는 별도 고정 archive를 그대로 사용한다.

### 28. 탐색 Agent의 같은 응답·지정 회의 중복 조회 방지

- `explorers/tools.py::_is_repeated`는 마지막 AI 응답을 제외하고 비교해 같은 응답 안의 동일 조회를 다시 실행한다. `_narrowed`가 현재 호출에만 지정 회의를 적용해 이전 호출의 원래 인자와 비교하므로, 회의를 맡긴 탐색에서는 같은 호출을 다음 응답에서 반복해도 통과한다. 고정ee38의 실제 runner·대본 모델·검색 port 기록에서 같은 응답/지정 회의 재호출/지정 회의로 같아지는 두 인자가 모두 실제 검색2회이고 서로 다른 질의도2회였다. 최초 범위 없는 검색의 scope-first 보충을1회로 잘못 가정한 측정 오류는 별도로 보존하고 명시 N1 조건에서 다시 확인했다.
- `_is_repeated`가 현재 요청을 받고 이전 AI 호출부터 현재 call ID 직전까지만 확인하게 한다. 이전 호출도 기존 `_narrowed`를 통해 같은 맡은 회의 범위에서 비교한다. 현재 뒤의 형제 호출은 보지 않는다. 기존 fingerprint 형식·중복 안내·보고·읽기 상한을 재사용하고 별도 조회 기록·지문·캐시·공통 정규화·락을 만들지 않는다. raw 입력과 이력은 바꾸지 않으며 provider 쓰기·승인 경계와 다른 탐색 수명도 건드리지 않는다.
- 유일 호출자는 같은 파일 `execute_once`다. `tests/unit/infrastructure/agent/chatbot/test_explorer_repeats.py`에서 실제 runner와 검색 도구를 연결해 같은 응답/지정 회의의 별도 응답/회피 인자 조합은 한 번만 읽고 두 tool_call 모두 답을 받는지 확인한다. 서로 다른 질의는 계속 실행되고 최초 근거가 다음 모델 입력에 남는지도 확인한다. 기존 실패 격리·취소·홉 상한 검사는 재사용한다.
- 검증: `uv run pytest tests/unit/infrastructure/agent/chatbot/test_explorer_repeats.py tests/unit/infrastructure/agent/chatbot/test_explorers.py tests/unit/infrastructure/agent/chatbot/test_explorer_hops.py tests/unit/infrastructure/agent/chatbot/test_sequential_tools.py -m 'not eval and not integration and not e2e and not benchmark and not pair' -q`와 Ruff/format/mypy를 실행한다. 이전 `_is_repeated`를 레포 밖 프로세스에 복원해 중복3조건의 실제 검색 횟수 단언이 실패하는지 확인하고 독립 tester를 거친다. 대본이 중복을 직접 발생시킨 검사이므로 실제 모델의 반복 빈도 감소나 최종 답 품질로 세지 않는다. 전체 관문은 필요한 후속 구현을 묶어 실행한다.
- 이 단계만 revert하면 이전 중복 판정으로 돌아간다. prompt·정책·API·DB·활성 모델과 기존bc/e88 실험군은 바꾸지 않는다.

### 29. 프로젝트 업무 목록의 v2 조회 통일

- `heymoa/reads.py`의 `workspace.project_tasks`는 v1 전체 목록을 읽으며 `explorers/workspace`도 프로젝트 전체 목록에 이 도구를 지시한다. 실제 도구·AgentApi·정규화에 합성80업무를 넣으면12642자 중4075자만 모델 입력에 남고 마지막 업무와 다음 위치는 없다. 기존 `workspace.search_tasks`에 project/limit을 주면 전체 수와 이어 읽기를 보존한다. 실제 workspace 탐색에서도 구형 도구가 바인딩되어 v1 요청을 보냄을 확인했다. 이는 client 출력·경로의 대본 재현이며 실제 server 조회량·LLM 선택 효과가 아니다.
- 구형 ReadOp와 그곳에서만 쓰는 `_ProjectArgs`를 삭제하고 workspace 지시문을 프로젝트 조건도 `workspace_search_tasks`로 읽도록 고친다. 이미 있는 project·limit·cursor·전체 수를 사용하며 도구 별칭·자동 v1 우회·새 필터/API/DTO/정책을 추가하지 않는다. provider의 쓰기 준비·승인·내부 before 조회는 그대로 둔다. 코드와 활성 prompt의 배포 조합 확인은 기존 배포 경계를 따른다.
- 변경 호출자는 공용 `heymoa.tool_specs`를 쓰는 root·workspace 탐색·provider 읽기다. 나머지 src/tests/benchmarks/docs에서 구형 이름 참조는 없음을 검색했다. `tests/unit/infrastructure/agent/chatbot/test_project_task_pages.py`에서 구형 호출은 실패 응답을 남기고 HTTP를 보내지 않는지, 직접/탐색의 기존 v2 도구는 같은 project·limit·다음 위치로 두 페이지를 읽고 전체 수·마지막 업무를 보존하는지 확인한다. 모델은 대본이므로 실제 질문의 자율 선택·전건 품질로 세지 않는다.
- 검증: `uv run pytest tests/unit/infrastructure/agent/chatbot/test_project_task_pages.py tests/unit/infrastructure/agent/chatbot/test_workspace_direct.py tests/unit/infrastructure/tools/test_heymoa_reads.py tests/unit/infrastructure/tools/test_read_output_lanes.py -m 'not eval and not integration and not e2e and not benchmark and not pair' -q`와 Ruff/format/mypy, 독립 tester를 실행한다. 구형 ReadOp 복원 시 무제한 HTTP 차단 단언이 실패하는지 확인한다. 단계28/29를 합쳐 마지막 전체 검사·짝 검사·교차 리뷰를 수행한다.
- 삭제 커밋만 revert하면 기존 도구와 안내로 돌아간다. DB·원본 자료·public 계약·운영 활성 prompt는 변경하지 않는다. 기존bc/e88 실험 archive와 도구 schema 비교는 그대로 고정하며 새 후보의 도구 감소를 별도 조건으로 기록한다.

### 30. 근거·전사 원문·초기 승인 목록의 순차 대기

- `_read_windows`, 전사 검색 `_render`, `TurnMap._read_approved`에 gather가 남아 후속 자료 조회를 미리 대기시킨다. 현재 턴의 동시 읽기 한도1을 적용한 실제 helper·TurnScopedContext 재현에서 첫 읽기의 RuntimeError 뒤에도 두 번째 구간/회의/승인 목록을 읽었다(`/tmp/app1160-stage30-verification/before.json`). 물리 동시 실행이2였다는 주장이 아니라 실패 뒤 불필요한 후속 조회가 실행되는 결함이다.
- `tools/proposals.py`, `tools/transcripts.py`, `context/retrievers/turn_map.py`의 세 읽기 묶음을 기존 순서대로 await한다. 각 파일의 미사용 asyncio import와 병렬 설명도 제거한다. 기존 자료별 ContextUnavailableError·KnowledgeReadError 처리, 순위·번호·정렬·부분 실패 안내는 유지한다. 예상 밖 예외·취소가 나면 뒤 자료를 시작하지 않고 전파한다. 서로 다른 턴은 독립 실행하며 새 락·캐시·재시도·helper·원장·정규화는 만들지 않는다. prompt 로딩·턴 종료 시 pending 정리는 자료 조회 묶음이 아니므로 바꾸지 않는다.
- 호출자는 proposal_open→_read_windows, transcripts_search→_render, TurnMap.build_sections→_approved→_read_approved다. `tests/unit/infrastructure/agent/chatbot/test_sequential_source_reads.py`에서 실제 도구/초기 지도 경로와 턴 조회 창구를 연결해 예상 밖 오류 뒤 미조회, 예상된 자료 실패 뒤 다른 근거·기존 안내 보존, 취소 전파를 확인한다. 기존 판 이력·전사 검색·지도 검사도 실행한다. 독립 tester는 다른 턴의 동시 진행과 정상 순서·번호·부분 결과 경계를 확인하며 이전 gather 복원 시 새 단언이 실제 실패하는지 검증한다.
- 검증: `uv run pytest tests/unit/infrastructure/agent/chatbot/test_sequential_source_reads.py tests/unit/infrastructure/agent/chatbot/test_turn_map.py tests/unit/infrastructure/tools/test_proposals.py tests/unit/infrastructure/tools/test_transcript_passages.py tests/unit/infrastructure/tools/test_transcript_source_boundaries.py -m 'not eval and not integration and not e2e and not benchmark and not pair' -q`, Ruff/format/mypy와 독립 tester를 실행한다. 단계 완료 뒤 관련 전체 관문·pair·증분 교차 리뷰를 실행한다. 이 변경의 실제 LLM 비용·품질은 별도 비교 전 미검증이며 이미 동결한 f02·bc/e88 실험 archive를 바꾸지 않는다.
- 세 파일과 관련 검사만 revert하면 이전 스케줄링으로 돌아간다. DB·API·정책·활성 prompt·원본 자료·참조표 저장 형식은 유지한다.

### 31. 승인 업무·출처 검토 항목·원본 명제의 식별자와 인계 구분

- 신규 origin 실제 모델8회에서 bc와f02 모두 승인 업무의 과거판 질문을 회의 명제로 보내 다른 ID를 조회했다. 현재/초기 비교에서도 origins.sourceItemId를 승인 항목 ID로 사용해404를 받고 정확한 기한을 확인하지 못했다. f02의 missing에는 초기 날짜가 남았지만 root는 알려진 출처 회의·검토 항목을 추가 확인하지 않았다. 원시는 `new-origin-master-01/comparison-f02-01/paid-first-01/`이며 입력·조건 오류가 없는 품질 실패다. 관계 이유·origins 전페이지의 양성은 유지해야 한다.
- `tools/explorers.py`의 knowledge 설명과 `prompts.yml`의 chat/base·explorers/knowledge에서 승인 항목/업무의 선택판, 회의 검토 항목, 회의 원명제의 조회 대상을 구분한다. 승인 업무의 명시 과거판은 같은 승인 itemId와 요청 revision으로 읽고, 회의 명제 ID로 바꾸지 않는다. K 번호는 특정 판이므로 다른 명시판을 읽을 때는 응답에서 확인한 item.reference.itemId를 사용한다. 최초 승인값과 task의1판·origins.revision이 항상 같다고 가정하지 않는다.
- `heymoa/knowledge_reads.py`의 item 설명과 직접 읽기 안내는 item.reference.itemId·origins.sourceItemId·origins.noteId·originalProposal을 각각의 대상에 연결한다. `heymoa/reads.py`의 검토본 설명과 root 지시문은 알려진 noteId/sourceItemId로 필요한 검토본 행을 대조하는 기존 직접 도구를 안내한다. 출처와 현재 검토본의 판이 다르면 과거 승인값을 확인했다고 말하지 않는다. knowledge가 역할 밖 자료를 더 읽어야 하면 기존 missing/searched에 필요한 값·알려진 원본 위치·확인/실패 범위를 보존해 root가 필요한 직접 읽기나 한정 위임을 고르게 한다. 원문에 없는 날짜·담당을 계산하거나 합성하지 않는다.
- 도구·인자·정책·역할별 binding·보고 schema·참조표·API·실패/중복 경계는 유지한다. ID 재작성·추론 분류기·조회 우회·새 검증·메모리·락·캐시는 추가하지 않는다. 문구와 설명만 바꾸며 구체적인 실험 ID·인명·날짜를 지시문에 넣지 않는다. 네 파일의 설명과 prompt만 revert하면 이전 절차로 복구된다.
- 검증: `uv run pytest tests/unit/infrastructure/tools/test_knowledge_query_reads.py tests/unit/infrastructure/tools/test_knowledge_query_boundaries.py tests/unit/infrastructure/agent/chatbot/test_explorers.py tests/unit/infrastructure/config/test_explorer_prompts.py -m 'not eval and not integration and not e2e and not benchmark and not pair' -q`, Ruff/format/mypy를 실행한다. 이미 있는 선택판·원본 위치·독립 페이지·binding 검사를 재사용하고 문구 존재 검사는 추가하지 않는다. 독립 tester는 schema 구조와 권한·판 경계를 약화하지 않았는지 확인한다. 의미적 행동은 실험 패인에서 고정594607 이전 조건과 새 후보의 같은4질문·gold로 비교하고, 실패한2질문의 올바른 대상/판·정답과 양성2질문의 과조회/전체성 보존을 확인한다. 새 프롬프트를 운영에 활성화하지 않으며 모델 비교 전에는 개선으로 판정하지 않는다.

### 32. 웹 검색 요청의 서버 도구 호출 예산 명시

- `GatewayWebSearch.search`는 결과 수만 제한하고 서버 도구 호출 수를 생략한다. OpenRouter의 [서버 도구 계약](https://openrouter.ai/docs/guides/features/server-tools#tool-call-limits)은 결과 수와 별도로 요청 안의 반복 호출 예산을 갖는다. 따라서 바깥의 `searches_per_turn`만으로 안쪽 검색 반복도 제한했다고 볼 수 없다. 실제 과금 반복을 관측했다는 주장이 아니라 현재 요청과 외부 계약에서 확인한 예산 전달 누락이다.
- `infrastructure/llm/web_search.py`의 기존 Responses 요청에 `max_tool_calls`를 명시해 `search(query)` 한 호출에서 검색 도구 한 단계만 실행하도록 한다. 현재 고정된 Parallel 검색 경로의 서버 재검색을 제한하며, 턴당 호출·결과 수·모델·엔진·prompt·출처 파싱·비용 집계·실패 처리·timeout은 유지한다. 새 정책 필드·클래스·재시도·검증 계층·락·캐시는 만들지 않는다. native 제공자 내부 조회 수나 SQL 수를 보장하는 값으로 확대하지 않는다.
- 호출자는 `tools/web.py`의 `build_web_search`, 조립은 container의 기존 `GatewayWebSearch`다. `tests/unit/infrastructure/llm/test_web_search.py`의 기존 실제 HTTP 요청 단언에 서버 호출 예산을 추가하고 웹 도구·gate의 허용/거절·실패·출처/비용 회귀를 함께 실행한다. 기존 코드를 레포 밖에서 복원하면 새 요청 단언이 실패하는지 확인한다. mock 검사는 발송 계약만 입증하며 실제 OpenRouter의 예산 준수·최신성·검색 품질은 별도 실험 전 미검증으로 남긴다.
- 검증: `uv run pytest tests/unit/infrastructure/llm/test_web_search.py tests/unit/infrastructure/agent/chatbot/test_web_search_tool.py tests/unit/application/chatbot/test_web_gate.py -m 'not eval and not integration and not e2e and not benchmark and not pair' -q`와 Ruff/format/mypy/import-linter를 실행한다. 이 단계만 revert하면 서버 기본 호출 예산으로 돌아가며 데이터·DB·API·운영 prompt에는 영향이 없다. 최신 공식 본문 fetch·새 모델 도입과 report-once 정책은 이 단계에 포함하지 않는다.

### 33. 저장 요약의 공용 조회 경로 통일

- `final-native-03/paid-first-01/` 실제 비교에서 후보는 저장 요약 부재와503 뒤 같은 저장 요약을 다시 요청했다. 초기 지도와 `meeting_summary`는 기존 `TurnScopedContext.read_summary`의 결과를 함께 쓰지만 root의 `workspace_meeting_review_summary`는 `AgentApi`로 별도 HTTP를 보낸다. 새 캐시를 만드는 대신 저장 요약 조회 도구를 기존 `meeting_summary`로 통일한다. 모델이 이름을 누락한 별도 실패를 이 변경으로 해결했다고 주장하지 않는다.
- `heymoa/reads.py`에서 중복 ReadOp를 제거하고 `ResolvedProfile.direct_tools`·`profiles.yml`의 workspace 탐색·내부 provider의 기존 읽기 역할에 `meeting.summary` 묶음을 넣는다. meetings 탐색의 기존 묶음은 유지한다. `chat/base`와 `explorers/workspace`는 공용 도구 이름을 안내한다. 별칭·자동 우회·새 도구·cache·보고/정책 필드를 만들지 않는다. 운영의 활성 prompt와 삭제 도구가 어긋나지 않도록 기존 배포 전 확인이 필요하다.
- `tools/notes.py`의 공용 도구는 N 번호와 canonical note ID를 기존 식별자 해석으로 받고 `sources.read_summary`를 호출한다. 서버4e89의 `InternalAnalysisAgentController.getMeetingReviewSummary`는 `@AgentRead(NOTE)`와 `requestedBy/turnId`를 사용하며 `AgentApiAccessHandler.requireLiveTurnOwner`·`GetMeetingReviewSummaryService`가 대화 워크스페이스·카드·노트 멤버 권한을 판정한다. AI의 별도 workspace 목록 선조회는 제거해 목록 장애가 known-ID 읽기를 막지 않게 한다. 이 서버 가드·내부 토큰·기존 오류/취소 전파와 턴 종료 시 폐기는 유지한다. 전사 검색처럼 서버 조회 전 AI 색인을 고르는 다른 도구의 범위 검사는 바꾸지 않는다.
- `rendering/notes.py`는 저장 요약 DTO를 직접 렌더하는 함수를 기존 요약 절 렌더·글자 예산과 공유한다. 목록 없이 읽은 요약에 회의 상태나 제목을 지어내지 않고 기존 참조 이름과 일반적인 저장 요약 부재를 사용한다. 기존 잘림 안내의 「전부」 표현도 실제 일부 노출·동일 인자 재조회 범위로 정정한다. 원문 재작성·마스킹·자동 재조회·새 메모리·버전·락은 없다.
- `test_note_summary.py`·`test_workspace_direct.py`에서 초기 지도→직결/탐색의 성공·NOT_AVAILABLE·실패 재사용과 다음 턴 재조회, N/raw ID를 실제 HTTP 대역으로 확인한다. 구형 도구 제거·역할 binding과 허용된 다른 읽기는 함께 확인한다. `test_scope_boundary.py`의 요약 전용 목록 선조회 기대는 서버 거절 전달·known-ID 읽기로 교체하며 전사 검색의 권한 검사는 유지한다. 잘린 요약은 보이지 않은 내용과 전체 확인 표현이 분리되는지 기존 renderer 검사에서 확인한다.
- 검증: 관련 notes/summary/scope/직결/탐색/도구 카탈로그 검사와 static4, 독립 tester를 실행한다. 수정 전 바인딩/도구를 레포 밖에 복원해 새 경로·추가 HTTP 단언이 실패하는지 확인한다. 여러 모듈의 조립과 권한 판정 경계가 바뀌므로 전체 pytest·benchmark·실제 server4e89 pair 및 교차 리뷰를 마친다. mock·fake-model은 실제 모델의 자율 종료·요약 품질이 아니다. 실험 pane은 같은 저장 요약 원천·질문으로 후속 HTTP·실패/부재 표현을 비교하며 새 후보를 기존5d 실행에 소급하지 않는다.
- 이 단계만 revert하면 중복 ReadOp·이전 바인딩·formatter로 돌아간다. DB·API·server·운영 prompt는 바꾸지 않으며 턴 간 캐시는 추가하지 않는다.
- 후속 정리: 제품 호출자가 없어진 `rendering/notes.py`의 `note_outline`과 `_summary`를 제거한다. renderer 테스트는 실제 공용 도구가 쓰는 `saved_summary`를 검사하고, 회의 상태별 요약 부재 안내는 여전히 사용하는 `scoped_index` 경로로 확인한다. 요약 본문·잘림·초기 지도·도구 실행은 바꾸지 않는다. 관련 renderer·summary·턴 지도·범위 검사와 static4, 독립 tester로 같은 동작을 확인한다. 재보고 루프의 책임 변경은 이 정리에 포함하지 않는다.

### 34. 웹 검색 전 참여자 확인의 전사 적재 제거

- `tools/web.py::_participants`는 사람 이름 확인을 위해 `sources.note`를 불러 전사·분석 전체를 읽는다. 기존 `AgentApi`의 `GET /internal/v1/notes/{noteId}`는 전사 없이 참여자 이름을 반환한다. server4e89의 `GetNoteService`·`NoteParticipantHandler`·`NoteQueryDaoImpl`은 탈퇴 여부로 지난 참여 기록을 제외하지 않으며, 지정 화자 이름도 같은 참여 기록의 계정·손님으로 풀린다. 이 상세의 이름과 기존 workspace 멤버·손님으로 검색어의 참여자 검사를 유지한다.
- `_participants`를 기존 note 상세 읽기와 `_names`에 연결한다. `_names`는 이름 행이 잘못됐으면 일부 이름만 빼지 않고 확인 불가로 반환하며, 해당 응답 직후 후속 조회를 멈춘다. 읽기 순서·동일 턴 요청자/가드·실패 시 미전송·개인 이름 검사와 웹 여는 조건·예산은 유지한다. 새 API·DTO·캐시·락·이름 재작성·검증 계층을 만들지 않으며, 웹 본문 fetch나 재보고 책임 변경은 포함하지 않는다.
- `test_web_search_tool.py`의 대역에 계약의 note 참여자 응답을 연결하고 실제 runner→도구→HTTP에서 전사 context를 읽지 않으면서 멤버·손님·회의 참여자 이름을 막고, 정상 공개 질의·메타데이터 실패·잘못된 응답·순차 실행을 확인한다. 이전 `_participants` 복원 시 전사 미적재 단언이 실제 실패하는지도 대조한다. 기존 web 도구/gate/adapter와 관련 sources 검사를 실행하고 static4·독립 tester·실제 server4e89 pair로 전송 계약을 확인한다. 실제 LLM 최신성·검색 품질·비용 절감으로 확대하지 않는다.
- 이 단계의 함수·대역·검사 변경만 되돌리면 이전 참여자 확인으로 복구된다. API·DB·정책·prompt·운영 배포 변경은 없다. 기존 실험은 frozen422를 유지한다.

### 35. APP 개발 브랜치에 최신 dev 반영

완료 체크포인트: `02827eec`. 실제 병합·검증 범위는 [리뷰11 기록](review.md#11회차--최신-dev-반영과-단계36-소비-대상-6cc596b5)에 남겼다.

- 사용자 요청의 병합 영향 대조에서 AI `origin/dev @ 414f1555`와 자동 병합 충돌이 없고, 정책·챗봇·회의 분석 관련 가상 병합 검사1312건이 통과했다. 공통 prompts 파일의 변경 키는 서로 겹치지 않는다. 원시는 `/tmp/app1160-dev-merge-check/`다. 실제 dev의 회의 분석은 요청 A의 SUMMARY와 화자 분리 뒤 요청 B의 RELATIONS·ITEM_ENRICHMENT를 분리하므로, 옛 테스트 기대값으로 새 서버 결과를 판정하지 않는다.
- 같은 APP worktree에서 확인한 dev SHA를 merge commit으로 반영한다. 공유 dev·서버·원본 실험 archive는 바꾸지 않는다. 충돌이 생기면 원문과 양쪽 의도를 대조하고, 프롬프트 각 키와 테스트 대역의 양쪽 변경이 모두 남는지 확인한다. 새 분석 구조를 챗봇 변경으로 다시 구현하지 않는다.
- 검증: `uv run pytest tests/unit/infrastructure/config/test_policies.py tests/unit/application/chatbot tests/unit/infrastructure/agent/chatbot tests/unit/infrastructure/server/test_context_source.py tests/unit/infrastructure/agent/meeting_analysis tests/unit/application/meeting_analysis -m 'not eval and not integration and not e2e and not benchmark and not pair' -q --tb=short`, Ruff/format·mypy·import-linter. 실제 pair는 새 서버 준비본과 함께 실행하며 기존4e89 결과를 옮겨 쓰지 않는다. 이 단계의 최종 제품 변경을 추가하기 전 관련 검사의 종료를 확인한다.
- 되돌리기: merge commit의 첫 부모를 유지해 revert할 수 있다. 새 저장·스키마·운영 변경은 없다. 최종 APP→dev 병합은 별도 승인·검증 대상이다.

### 36. 최신 회의 연결 계약의 단계·두 원본·충돌 소비

완료 체크포인트: 제품 `c52838f4`, 최종 테스트 `6cc596b5`. 증분 리뷰 합의와 새 서버 pair의 실제 범위·최초 시험 오류는 [리뷰11 기록](review.md#11회차--최신-dev-반영과-단계36-소비-대상-6cc596b5)을 따른다. 전체spec12·실제 모델·운영 완료를 뜻하지 않는다.

- 기존 spec의 v2 조회 위치 보존 요구를 새 APP-1159 계약에 맞춘다. 서버가 소유한 필드·원본 선택 의미는 준비본의 `AgentMeetingLinksRequest/Response`, `GetAgentMeetingLinksService`, 생성 계약을 따른다. 새 탐색 정책이나 판단 계층을 정하는 변경은 아니다. 현재 AI는 정상 SUMMARY-only 응답과 SUMMARY 탐색 위치를 거절하며 `/tmp/app1160-dev-merge-check/ai-contract-reproduction.json`에 재현이 있다.
- `tools/heymoa/meeting_reads.py`의 기존 인자와 설명, `reads.py`의 query 이름 변환, `server/schemas/meeting_queries.py`의 응답 위치 해석을 바꾼다. 선택한 두 요청 ID의 null과 phase를 보존한다. 원본 탐색의 예산 종료는 phase 자체로도 이어질 수 있으며, 연결 페이지의 위치와 혼합하지 않는다. 모든 응답을 RELATIONS 요청 하나에 연결하던 가정을 제거한다.
- 같은 ReadOp의 결과 집계에 conflicts를 포함하고, 원본 명제의 정확한 판·승인 끝점·이유·근거는 받은 그대로 반환한다. raw outgoing에 삭제 후 재연결 overlay가 포함됐다고 설명하지 않는다. origins의 삭제 회의 null도 원본 그대로 보존한다. 새 DTO 계층·helper·상수·fallback·cursor 저장·락·원본 버전은 추가하지 않는다.
- `test_meeting_query_reads.py`와 `test_meeting_query_boundaries.py`의 기존 대역·회귀를 생성 계약과 서버 직접 서비스 회귀에 맞춘다. SUMMARY-only와 선택한 RELATIONS+SUMMARY 탐색, 위치 없는 단계 전환, 양수/0 인덱스, 같은 위치 재시도, conflicts-only 건수·승인 끝점, 잘린 출력의 제어 정보, 잘못된 위치·403/409/503·취소를 실제 도구→HTTP 대역으로 확인한다. 생성 문서 예시는 mock이며 실제 DB HTTP 기록으로 세지 않는다.
- 검증: `uv run pytest tests/unit/infrastructure/tools/test_meeting_query_reads.py tests/unit/infrastructure/tools/test_meeting_query_boundaries.py tests/unit/infrastructure/tools/test_heymoa_reads.py tests/unit/infrastructure/agent/chatbot/test_meeting_tool_roles.py -m 'not eval and not integration and not e2e and not benchmark and not pair' -q --tb=short`, static4·독립 tester. 수정 전 DTO/인자를 레포 밖에 복원하면 새 정상 페이지의 실패 단언을 검출해야 한다. 최종 전체pytest·benchmark·새 서버b752 pair와 실제 continuation 왕복은 각각의 실행 범위로 기록한다. pair의 기존 분석 요청 기대값을 임의로 완화하지 않고 단계35의 최신 dev 검사를 사용한다.
- 되돌리기: 인자·응답 schema·params·설명·테스트를 함께 revert한다. 새 서버 소비 반영 이전의4e89 검증 결과는 원래 범위로 보존한다. 실제 모델 자율 선택·삭제 회의에 대한 답변 품질은 별도 실험 대상이다.

### 이후 조회 모듈의 원칙

1. 알려진 안건·명제·승인 항목 ID와 근거 페이지, 전사 경계 페이지를 기존 어댑터·도구에서 연결한다.
2. 승인 지식·원본 명제의 다중 홉과 여러 continuation·목표 조건·관계 종류/방향·부분 상태를 소비한다. 기존 GraphRetriever의 회의 분석 소비자는 별도로 보존한다.
3. 단순 직접 조회의 오케스트레이터 노출, 턴 안 순차 실행과 성공 결과 재사용을 기존 실행 구조에서 적용한다.
4. 전사 전건 요청의 고정 끝 순번과 통합·실패 범위를 연결한다. 일반 요약 경로와 구분한다.

각 모듈 시작 전 실제 계약·DTO·호출자를 대조해 이 plan의 파일·검증 경계를 구체화한다. 모듈마다 구현 SHA를 실험 패인에 넘긴다. 기존 합본과 원천의 중복 제거·표적 coverage·반복 계측은 실험 패인 소유이며, 제품 쪽에서 새 계측 체계를 만들지 않는다.

## 마지막 관문

단계2와 tester 변경을 합친 뒤 레지스트리 검증 전문을 한 번 실행하고 `uv run ruff format --check .`도 실행한다. 변경한 코드가 통과한 SHA를 리뷰한다. 실제 모델 비교가 예산·실행 조건으로 불가능하면 그 범위를 미검증으로 남기며 성공률을 만들지 않는다.

## 안 하는 것

Jev/reranker나 새 그래프 DB·계측 체계는 추가하지 않는다. 한 조회 모듈의 완료를 APP-1160 전체 완료로 대체하지 않는다. server·AWS·운영 prompt 활성화·병합·배포는 하지 않는다.
