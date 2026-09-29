# Agent 실행 구조 — 구현 순서

- 이슈: [APP-764](https://linear.app/minswon/issue/APP-764) — 부모 [APP-605](https://linear.app/minswon/issue/APP-605)
- spec: docs `docs/app-605/agent-lane-orchestration:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-605/spec.md` @ `f3a2894`
- 프로젝트 브랜치: 없음. PRO-48의 heymoa-ai 작업은 `dev`로 바로 올린다(APP-600과 같다)
- APP 브랜치: `feat/app-764/agent-execution` ← `feat/app-605/agent-lane`
- 병합: APP → `feat/app-605/agent-lane` squash(PR 없음, 검사 넷과 짝 검사 통과 뒤). APP-605 자식이 다 들어온 뒤 부모 → `dev` PR
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. `asyncapi-web-server.yml`의 `tool_call_start.tool`은 자유 문자열이라 lane이 부르는 읽기 도구를 지금 이름 그대로 카드로 흘릴 수 있다. `thinking_delta`·`text_delta` 모양도 그대로다. 인용 표식은 스트림 전에 걷어내므로 `TurnFinished.content`(저장본)에도 안 실린다. `openapi3-ai.yml`의 agent-chats 요청·응답은 건드리지 않는다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | spec에 우리 수치는 없다. 섞인 호출 거절·과소 조회·리트리버 반복 빈도는 spec이 미측정이라 적었고, 1단계와 2단계가 그것을 재는 계측부터 넣는다. 외부 논문 수치는 plan 판정에 쓰지 않는다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 그래프를 조립·호출하는 곳이 여섯이다: `agent/chatbot/runner.py`, `agent/chatbot/builder.py`, `container/lanes.py`(`build_chat`), `observability/metrics/report.py`, `benchmarks/chat/run.py`, `tests/doubles/assembly.py`. 단위 테스트는 `tests/unit/infrastructure/agent/chatbot/` 20개와 `tests/unit/application/test_context_sufficiency.py`, 통합은 `tests/integration/test_chat_tools_loop.py`. DB 마이그레이션은 없다. checkpoint state 키가 늘어나므로 옛 대화의 checkpoint를 새 그래프가 읽는지 5단계에서 확인한다 |
| 되돌리기 | 복구 비용은 얼마인가 | 저장 데이터를 바꾸지 않는다. 새 구조는 5단계부터 정책 값 `execution`(`legacy`·`modes`)으로 고르고 기본은 `legacy`로 둔다. 되돌림은 값 하나다. 1·2·3단계는 두 구조가 같이 쓰는 개선이라 각각 revert 한 번으로 돌아간다. 승인 대기 중인 턴이 구조 전환을 넘으면 재개가 깨질 수 있어, 전환은 대기 중인 승인이 없는 턴에서만 일어나게 한다 |
| 사람에게 물은 것 | spec의 열린 질문에 답이 났나 | 인용 관문은 그림자로 두고 표식은 스트림 전에 걷어낸다(사용자 결정, spec `12ae637`). 직결 도구 존치·강도 대 모델 교체·관문을 막는 쪽으로 바꿀지는 8단계 벤치마크 결과로 정하는 열린 질문이고 이 plan에서 답하지 않는다. 명제·관계 lane은 APP-605의 다음 자식이라 이 이슈 범위 밖이다. 부모 브랜치는 APP-600(#197)이 들어간 `dev` `b6530888` 위에 있고, #197은 채팅 agent 코드를 건드리지 않았다(`container/lanes.py`의 DB 연결 예산, 실시간 프롬프트, `tests/doubles/assembly.py`의 엔진 생성만 바뀜) |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `infrastructure/runtime.py` | 턴 실행 맥락. 가변 set·dict 셋 | 턴에 한 번 만든 기본 맥락 섹션을 담는 자리 하나 추가 |
| `agent/chatbot/orchestrator/model.py` | 모델 노드가 매번 리트리버를 돌림 | 턴 맥락을 한 번만 조립해 재사용 |
| `agent/chatbot/context/retrievers/corrective.py`, `application/services/context_sufficiency.py` | 낱말 겹침으로 미리 검색 | 삭제. `profiles.yml`의 `context: corrective`는 `scoped`로 |
| `agent/chatbot/citation_marks.py` | (신규) | 인용 표식 정규식, 스트림 청크 경계를 넘는 걷어내기, 전문에서 인용 추출. 모델이 보는 형식이라 infrastructure |
| `application/services/reading/citations.py` | (신규) | 주장·인용·번호표를 받아 근거 없는 주장 수를 내는 순수 함수. 프레임워크 없이 참인 판정이라 application |
| `agent/chatbot/stream/events.py`, `session.py` | 답 텍스트를 그대로 흘림 | 흘리기 전 표식 걷어내기, 턴 끝에 그림자 관문 결과를 계측에 기록 |
| `application/dto/reading.py` | (신규) | `ReadResult`(spec의 EvidenceEnvelope)·`Citation`·`ReadPlan`·`LaneRequest`. 우리 말(회의·프로젝트·근거)로 쓰고 계약 이름을 안 쓴다 |
| `application/policies/chat.py` | profile·provider·intent 정책 | `execution` 스위치, lane 목록, DAG 예산, DYNAMIC k·n, 자리별 `NodeSpec`(답·충분성·DYNAMIC 단계·합성) |
| `application/services/reading/plan.py` | (신규) | 제출된 계획을 허용 lane·인자·예산으로 검증해 DAG로 만드는 순수 함수 |
| `application/services/reading/join.py` | (신규) | 봉투 합치기(중복·판·충돌)와 코드 충분성 신호(맞음·틀림·모호) |
| `agent/chatbot/lanes/` | (신규) | `meeting.py`·`project.py`: 기존 읽기 도구(`tools/notes.py`·`transcripts.py`·`project_knowledge.py`·`knowledge_graph.py`)를 코드 사다리로 부르는 Read Skill. `graph.py`: 계획 → 병렬 실행 → 합치기 → DYNAMIC 서브그래프. 도구 카드가 나가도록 lane 전용 메시지 채널을 둔다(provider 채널과 같은 방식) |
| `agent/chatbot/builder.py`, `orchestrator/` | 갈래 레지스트리·라우터 | `modes`일 때 계획 도구와 쓰기 핸드오프만 바인딩. 읽기+쓰기 혼합은 읽기만 실행하고 쓰기에 다시 부르라고 답함. `legacy`일 때 지금 그대로 |
| `infrastructure/policies/profiles.yml`, `prompts.yml` | profile 하나 | `execution`·lane·예산·자리별 모델. `chat/scoped`에 계획 도구와 인용 표식 규칙, 새 프롬프트 `chat/sufficiency` |
| `observability/metrics/report.py` | 턴 계측 | 모드·근거 없는 주장 수·표식 샘·계획 거절·lane별 조회 수 |
| `benchmarks/chat/run.py`, `tests/doubles/assembly.py` | 지금 그래프만 돈다 | `execution` 값으로 비교군을 고름 |

`agent/chatbot/lanes/`와 `application/services/reading/`(계획 검증·합치기·인용 관문)를 폴더로 두는 이유는 같은 개념의 파일이 각각 셋이 되기 때문이다. 근거 봉투 DTO는 파일 하나라 `application/dto/reading.py`에 둔다. spec의 EvidenceEnvelope를 코드에서는 `ReadResult`라 부른다 — `evidence`는 `writing-code.md`가 바깥과 묶인 자리에만 남기는 옛 어휘다. Read Skill은 모델 루프가 없지만 LangGraph 노드와 도구 객체를 부르므로 application이 아니라 infrastructure에 둔다. 검증·합치기·관문처럼 프레임워크 없이 참인 판정은 application으로 뺀다.

## 순서

```mermaid
flowchart LR
    S1[1 턴 맥락 한 번] --> S5
    S2[2 표식 걷어내기 · 그림자 관문] --> S8
    S3[3 낱말 겹침 제거] --> S5
    S4[4 봉투 · Read Skill] --> S5[5 계획 도구 · FIXED_DAG]
    S5 --> S6[6 합치기 · 충분성 · DYNAMIC]
    S6 --> S7[7 자리별 모델]
    S7 --> S8[8 벤치마크 비교군]
```

1·2·3·4는 서로 기다리지 않는다. 5부터는 앞 단계 위에 쌓인다.

### 1. 턴 맥락 한 번 조립

- 바꾸는 것: `runtime.py`에 턴 맥락 자리를 두고 `orchestrator/model.py`가 첫 호출에만 리트리버를 부른다. 승인 재개는 새 조각에서 한 번 다시 조립한다
- 검증: `uv run pytest tests/unit/infrastructure/agent/chatbot -q` 와 새 테스트(도구를 두 번 오가는 턴에서 리트리버·승인 지식 읽기가 한 번씩)
- 되돌리기: 이 커밋만 revert

### 2. 인용 표식 걷어내기와 그림자 관문

- 바꾸는 것: `agent/chatbot/citation_marks.py`·`application/services/reading/citations.py` 신규. `chat/scoped`에 문장마다 인용 표식을 다는 규칙. `stream/events.py`가 텍스트를 흘리기 전에 표식을 걷어내고, 청크 경계에 걸린 표식은 짧게 모았다 판정한다. `session.py`가 턴 끝에 관문을 돌려 근거 없는 주장 수를 계측에 남긴다. `TURN_CONTENT`에는 걷어낸 본문을, 메시지 이력에는 전문을 둔다
- 검증: 걷어내기 단위 테스트(청크 경계 분할 전 경우), 관문 단위 테스트(번호표 밖 번호·없는 번호·주장 없는 대화형 답), `uv run pytest tests/unit -m "not eval and not integration and not e2e and not benchmark" -q`
- 되돌리기: 이 커밋과 프롬프트 줄만 revert. 저장된 답에는 표식이 없으므로 남는 것이 없다

### 3. 낱말 겹침 판정 제거

- 바꾸는 것: `corrective.py`·`context_sufficiency.py`와 그 테스트 삭제, `profiles.yml`의 `context`를 `scoped`로. 미리 검색하던 몫은 `legacy`에서는 모델의 검색 도구가, `modes`에서는 lane이 맡는다
- 검증: 단위 테스트, `uv run lint-imports --cache-dir .cache/import-linter`, `grep -rn "context_sufficiency\|Corrective" src tests benchmarks`가 0건
- 되돌리기: revert. 그 사이 `legacy` 품질 변화는 8단계 벤치마크의 기준선 회차로 본다

### 4. 근거 봉투와 회의·프로젝트 Read Skill

- 바꾸는 것: `application/dto/reading.py`, `agent/chatbot/lanes/meeting.py`·`project.py`. 사다리는 기본 맥락·정확한 번호 → 범위 우선 전사 검색 → 전사 전문(상한 안) / 승인 항목 목록·상세 → 관계 다단계 읽기. 번호표는 지금 `ChatReferences`를 이어 쓴다. 아직 그래프에 붙이지 않는다
- 검증: 대역(`tests/doubles`)으로 lane마다 봉투의 reference·coverage·못 읽은 범위·중단 이유 단위 테스트
- 되돌리기: 신규 파일뿐이라 revert로 끝난다

### 5. 계획 도구와 FIXED_DAG 실행

- 바꾸는 것: `application/services/reading/plan.py`, `agent/chatbot/lanes/graph.py`, `builder.py`·`orchestrator/`의 `execution` 분기, 정책·프롬프트. 계획 도구 호출 하나를 검증해 lane을 병렬 실행하고 합친 봉투를 계획 호출의 도구 결과로 돌려준다. 읽기와 쓰기 핸드오프가 섞이면 읽기는 실행하고 쓰기에는 다시 부르라고 답한다. 기본값 `legacy`
- 검증: 계획 검증 단위 테스트(없는 lane·잘못된 인자·예산 초과·순환), `tests/integration/test_chat_tools_loop.py`를 두 `execution` 값으로, 옛 대화 checkpoint를 새 그래프가 읽는 통합 테스트, `uv run pytest -m "pair and not eval"`
- 되돌리기: 기본값이 `legacy`라 배포해도 동작이 안 바뀐다. 커밋 revert도 가능하다

### 6. 합치기·충분성·DYNAMIC

- 바꾸는 것: `application/services/reading/join.py`, `lanes/graph.py`의 DYNAMIC 루프. 코드 신호가 모호일 때만 `chat/sufficiency`로 저비용 모델을 부른다. 미완료 branch 상위 k개를 깊이 n까지 늘리고 반복 서명·무진전·예산에서 부분 결과로 끝낸다
- 검증: 합치기·충분성 단위 테스트(맞음·틀림·모호, 판 혼합 충돌), DYNAMIC 상한 단위 테스트(k·n·반복·무진전), 단위 전체
- 되돌리기: 정책의 DYNAMIC 깊이를 0으로 두면 FIXED_DAG만 돈다. revert도 가능하다

### 7. 자리별 모델과 강도

- 바꾸는 것: 답·충분성·DYNAMIC 단계·합성 자리의 `NodeSpec`을 정책에서 읽고, 여러 lane이 충돌하거나 다관점일 때만 합성 자리로 올리는 임계값 규칙. 사용량을 자리별로 계측에 남긴다
- 검증: 정책 로드 단위 테스트(`tests/unit/application/test_model_specs.py` 확장), 합성 승격 규칙 단위 테스트, `uv run mypy`
- 되돌리기: 자리마다 지금 값을 기본으로 두므로 값만 되돌리면 된다

### 8. 벤치마크 비교군

- 바꾸는 것: `benchmarks/chat/run.py`가 `legacy` / `modes`(병렬 lane 1개 = 순차 Read) / `modes`(병렬) 셋을 같은 케이스·원문·예산으로 돈다. 보고서에 모드별 호출 수, 첫 답 글자 지연, 비용, 모드 정확도, 근거 없는 주장 수, 표식 샘, 권한 밖 노출·허위 인용·판 혼합을 개별 gate로
- 검증: `uv run pytest -m "benchmark and not eval"`, 카세트 replay로 과금 없이 보고서가 나오는지. 과금 회차는 사용자 승인과 `max_usd` 안에서만
- 되돌리기: 벤치마크 코드만이라 revert로 끝난다

## 마지막 관문

8단계까지 커밋한 뒤, 부모 브랜치로 squash하기 전에 한 번 통째로 돌린다.

`uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

그다음 `uv run pytest -m "pair and not eval"`을 `execution`이 `legacy`·`modes`인 두 상태로 돌린다. `heymoa-app:local` 이미지가 없어 안 돌면 통과로 세지 않는다. 기본값을 `modes`로 바꾸는 것은 과금 벤치마크 결과를 사용자가 확인한 뒤 따로 한다.

## 안 하는 것

- 명제·관계 lane: APP-605의 다음 자식. 색인과 관계 서비스는 `dev`에 있지만 실시간 관계 스위치가 꺼져 있다(APP-737)
- 한국어 검색 방식 비교, typed Anchor와 범위 세 축, Web lane, 다층 cache, 외부 반출 Guardrail, 전역 lane: APP-605의 뒤 자식
- 인용 관문을 막는 쪽으로 바꾸기: 그림자 수치를 본 뒤 정한다
- 채팅 턴 잠금(`PgTurnLock`)을 임대로 바꾸기: [APP-766](https://linear.app/minswon/issue/APP-766)
- 쓰기 위임 구조(provider 서브그래프·승인 게이트) 변경

---

<!--
규약
- 날짜를 쓰지 않는다. 순서는 이슈 번호가, 시점은 git 과 Linear 가 안다.
- 상태·진행률을 쓰지 않는다.
- 설계 근거를 다시 쓰지 않는다. spec 을 가리킨다.
- 이 파일은 작업 레포의 docs/issues/APP-nnn-<slug>/plan.md 에 저장한다.
- 보조 문서는 같은 이슈 폴더의 docs/ 아래에만 저장한다.
-->
