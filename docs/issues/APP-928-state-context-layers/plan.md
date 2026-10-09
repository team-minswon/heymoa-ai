# 채팅 agent 상태별 컨텍스트와 지시문 층 구현 순서

- 이슈: [APP-928](https://linear.app/minswon/issue/APP-928)
- spec: docs `docs/app-928/state-context-layers:projects/PRO-56-인앱-에이전트-도구와-컨텍스트/spec/APP-928/spec.md` @ `dd22eee`
- 프로젝트 브랜치: `pro-56/인앱-에이전트-도구와-컨텍스트` ← `dev`
- APP 브랜치: `feat/app-928/state-context-layers` ← `pro-56/인앱-에이전트-도구와-컨텍스트`
- 병합: APP → PRO는 마지막 관문을 통과한 뒤 `merge-worktree.sh`로 squash합니다(PR 없음). PRO → `dev`는 프로젝트의 ai 이슈(APP-928, APP-929)가 모두 들어간 뒤 PR을 열어 rebase합니다
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | `openapi3-ai.yml`은 ai가 원본이고, 구현이 먼저 들어간 뒤 계약을 고칩니다(contracts/README.md 2.1절). 두 필드 `noteStates`, `requestedAt`은 선택 필드로 더합니다. 요청 기반 `presentation/schemas/base.py`의 `Wire`가 `extra="forbid"`라서 server가 먼저 보내면 422가 납니다. 그래서 ai를 먼저 배포합니다. 이 순서는 server 담당과 합의했습니다. 응답 쪽 `ServerBody`는 모르는 필드를 무시하므로, server가 `speakerAssigned`를 먼저 보내도 깨지지 않습니다(`infrastructure/server/schemas/base.py`). 기존 내부 읽기 경로에는 `turnId`가 필수가 되지 않습니다(server 담당 확인) |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | spec은 숫자를 옮기지 않고 `profiles.yml` 주석의 되돌리는 신호(TTFT p95, 거짓 부재)를 가리킵니다. 바꾸기 전 기준선은 아직 없습니다. 1단계에서 지금 `dev` 코드로 먼저 잽니다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 아래 「건드리는 것」 표가 전부입니다. 확인 방법은 둘입니다. `select_profile`·`_graph_for`·`ResolvedProfile`·`ProfileSpec`의 호출부를 grep으로 셌습니다. 프롬프트 키 `chat/note`·`chat/project`·`chat/workspace`를 참조하는 곳도 셌습니다(src 2곳, tests 10곳). DB 마이그레이션은 없습니다. checkpoint 스키마도 바뀌지 않습니다. 단, 그래프가 하나로 바뀌므로 배포 순간 승인을 기다리던 대화는 6단계 테스트로 지킵니다. Langfuse 운영 프롬프트에 새 이름(`chat/base`, `chat/guide/*`)을 등록해야 합니다. 등록 전에는 yml fallback이 쓰이고 drift 점검이 경고합니다 |
| 되돌리기 | 복구 비용은 얼마인가 | 저장 데이터를 바꾸지 않습니다. 되돌리기는 ai 이미지 롤백 한 번입니다. 정책 값(보조 블록 크기, `meeting` 강도)은 배포 하나로 바뀝니다. server가 새 필드를 보내기 시작한 뒤 ai를 이 PR 이전으로 롤백하면 422가 납니다. 그때는 server가 필드를 빼는 것이 먼저입니다 |
| 사람에게 물은 것 | spec의 열린 질문에 답이 났나 | 측정 표본: 사용자가 「기존 케이스 복제」를 골랐습니다. chat-agent-pool-201의 note 케이스를 같은 질문으로 두고 `noteStates`만 회의 중과 검토로 바꿔 돌립니다. 시각의 시간대: 사용자가 「server와 계약 통일」을 골랐습니다. server가 `requestedAt`(USER 행 생성 시각, +09:00)을 싣고 ai는 환산하지 않습니다. spec `251b450`에 반영돼 있습니다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/presentation/schemas/chat.py` | 턴·재개 요청. 범위와 요청자만 받습니다 | `noteStates`(항목: `noteId`, `meetingStatus`, `analysisFlowStatus` 문자열)와 `requestedAt`(오프셋 있는 datetime)을 선택 필드로 받아 `to_turn()`에 넘깁니다 |
| `src/heymoa/domain/entities/chat.py` | `ChatTurn`. 범위 id와 요청자를 담습니다 | 노트별 상태 값 객체와 `requested_at`을 더합니다. `noteIds`에 없는 노트의 상태는 여기서 버리고 그 수를 돌려줍니다. 로그는 router가 남깁니다 |
| `src/heymoa/application/policies/chat_scope.py` | 두 축 `Scope`, `SCOPES` 넷, `ProfileMatch(notes, projects)` | 네 축 `(notes, projects, meeting, reviewable)`으로 바꿉니다. `SCOPES`에는 가능한 조합만 남깁니다. 회의 중·검토는 노트가 있을 때만 참입니다. 턴에서 축을 뽑는 함수도 여기 둡니다 |
| `src/heymoa/application/policies/chat.py` | `ProfileSpec`이 `explorers`·`providers`·`overrides`를 갖고, `ResolvedProfile`이 그것을 풉니다 | 정책에 정의된 `explorers`·`providers` 전부가 카탈로그입니다(정의 순서가 도구 순서). 새 키를 만들지 않습니다. `ProfileSpec`에서 셋을 빼고, 모르는 키는 거절하게 하고(`extra="forbid"`) `context`(보조 소스 이름)를 더합니다. `ResolvedProfile`은 카탈로그에서 explorers와 providers를 채웁니다. `connected_providers`는 그대로 둡니다. 컨텍스트 소스 정의(`ContextSourceSpec`)와 이름 검사도 여기 둡니다 |
| `src/heymoa/infrastructure/policies/profiles.yml` | profile 셋, 각자 탐색 agent·provider | profile에서 `explorers`·`providers`를 뺌(정의 블록이 카탈로그), profile 다섯(`meeting`, `review`, `note`, `project`, `workspace`), `context_sources`(`recent_transcript`, `review_digest`)와 그 줄 수·글자 수 |
| `src/heymoa/infrastructure/policies/prompts.yml` | `chat/note`·`chat/project`·`chat/workspace`·`chat/scoped` | `chat/base`(맡김 구조), `chat/scoped`(직결 구조 기본), `chat/guide/{meeting,review,note,project,workspace}`. 기본 지시문만 슬롯을 갖고, 안내 절에는 슬롯이 없습니다 |
| `src/heymoa/infrastructure/agent/chatbot/runner.py` | profile마다 그래프 하나(`_graph_for`) | 그래프 하나. `session()`과 `pending_approval()`이 profile을 골라 `AgentContext`에 싣고, 그래프는 고르지 않습니다 |
| `src/heymoa/infrastructure/agent/chatbot/builder.py` | `build_agent_graph(profile, …)` | 카탈로그 기준으로 한 번 조립합니다. 오케스트레이터 모델은 노드가 턴마다 고릅니다 |
| `src/heymoa/infrastructure/runtime.py` | `AgentContext` | 이 턴의 `ResolvedProfile`을 더합니다 |
| `src/heymoa/infrastructure/agent/chatbot/orchestrator/model.py` | 그래프에 묶인 모델 하나와 프롬프트 하나 | 턴의 profile에서 모델(`ModelRegistry.chat_model`, 옵션 키 캐시)을 고릅니다. 기본 지시문과 안내 절은 함께 resolve하고, 안내 절을 기본 지시문의 첫 슬롯 앞에 끼웁니다. 상황·보조 블록은 접은 이력 안에서 이번 턴 사람 메시지 바로 앞에 끼워 모델에만 넘기고, state에는 쓰지 않습니다 |
| `src/heymoa/infrastructure/agent/chatbot/context/situation.py` | (신규) | 상황 블록 렌더링: 요청자, `requestedAt`, 범위 노트별 지도 번호와 두 상태. `<evidence>`로 감쌉니다(`rendering/data_tags.fence`) |
| `src/heymoa/infrastructure/agent/chatbot/context/sources.py` | (신규) | 보조 소스 둘. 둘 다 이미 턴 캐시가 있는 `context.sources.note()`를 읽어 HTTP를 늘리지 않습니다. 파일 하나짜리 폴더를 만들지 않습니다 |
| `src/heymoa/infrastructure/server/schemas/context.py`, `src/heymoa/application/dto/notes.py` | 전사 줄 `speaker`만 받습니다 | `speakerAssigned`(없으면 None)를 받아 `SpokenLineDto`에 싣습니다 |
| `tests/unit/application/chatbot/test_chat_policy.py`, `tests/unit/infrastructure/agent/chatbot/test_orchestrator_{binding,prefix}.py`, `test_turn_map.py`, `test_approval_gate.py`, `tests/unit/infrastructure/config/test_{prompt_examples,scope_prompt_semantics,policies}.py`, `tests/unit/infrastructure/llm/{test_startup,test_registry,test_models}.py`, `tests/factories/{policies,chat}.py` | 세 profile과 profile별 그래프 가정 | 단계마다 해당 테스트를 고칩니다 |
| `benchmarks/chat/cases.py`, `benchmarks/chat/run.py` | 케이스의 `profile`이 노트를 붙일지만 정합니다 | 케이스에 `noteStates`를 실을 수 있게 합니다. 복제 케이스는 실행 인자로 상태만 바꿉니다 |
| `docs/issues/APP-928-state-context-layers/docs/` | (신규) | 기준선과 바꾼 뒤 측정 결과. 마감 때 보고서를 spec 폴더 `docs/`로 옮깁니다 |

배치를 정한 것:
- 보조 소스는 `context/retrievers/`가 아니라 `context/sources.py`에 둡니다. retriever는 지도처럼 이력 앞 섹션을 만들고, 소스는 이력 뒤 블록을 만듭니다. 자리가 달라 섞지 않습니다.
- 축 뽑기는 `application/policies/chat_scope.py`에 둡니다. 상태 값 판정(`IN_PROGRESS`·`PAUSED`, `REVIEWABLE`)이 정책 판단이라 domain이 아닙니다.

## 순서

```mermaid
flowchart LR
    S2["2 턴 요청 필드"]
    S2 --> S3["3 네 축 profile"]
    S3 --> S4["4 도구 카탈로그"]
    S4 --> S5["5 그래프 하나"]
    S5 --> S6["6 기본 지시문 + 안내 절"]
    S5 --> S7["7 상황 블록"]
    S7 --> S8["8 보조 블록"]
    S8 --> S8b["8b 화면 글의 번호표 정리"]
    S6 --> S9["9 기준선과 바꾼 뒤 측정"]
    S8b --> S9
```

6과 7은 서로 기다리지 않습니다. 둘 다 5의 모델 노드 위에서 일하고, 고치는 곳도 다릅니다. 6은 지시문 조립을, 7은 이력 뒤 블록을 고칩니다.

### 1. (9단계로 옮김)

기준선은 바꾸기 전 `dev` 커밋(`9559bdf`)을 재는 것이라 언제 돌려도 같은 값이 나온다. 과금 실험이라 예산 승인과 함께 9단계에서 기준선과 바꾼 뒤를 한 번에 잰다(사용자 결정). 구현은 측정을 기다리지 않는다.

### 2. 턴 요청의 노트 상태와 시작 시각

- 바꾸는 것: `presentation/schemas/chat.py`, `domain/entities/chat.py`. 두 필드를 받아 `ChatTurn`에 싣습니다. `noteIds`에 없는 노트의 상태는 버리고 `count`만 WARN으로 남깁니다
- 검증: `uv run pytest tests/unit/presentation tests/unit/application/chatbot/test_chat_message.py`. 필드가 있을 때, 없을 때, 모르는 상태 값일 때, 범위 밖 노트일 때를 확인합니다
- 되돌리기: 이 커밋만 revert하면 됩니다. 아직 아무도 새 값을 읽지 않습니다

### 3. 네 축 profile 고르기

- 바꾸는 것: `chat_scope.py`, `ChatPolicy.select_profile`, `_reject_unreachable_profiles`. `profiles.yml`에 `meeting`과 `review` profile을 더합니다. 이 단계에서는 지시문으로 `chat/note`를 그대로 가리킵니다
- 검증: `uv run pytest tests/unit/application/chatbot/test_chat_policy.py tests/unit/infrastructure/config`. 상태 조합마다 기대한 profile이 골라지는지, 상태가 없으면 지금과 같은지, 안 골라지는 profile이 기동을 막는지 확인합니다
- 되돌리기: revert 한 번입니다. 그래프는 아직 profile마다 있으므로 새 profile도 자기 그래프를 씁니다

### 4. 도구 카탈로그 한 벌

- 바꾸는 것: 정의 블록을 카탈로그로 쓰기, `ProfileSpec`에서 세 필드 제거, `ResolvedProfile`, `builder._validate_profile`, `profiles.yml`
- 검증: `uv run pytest tests/unit/infrastructure/agent/chatbot/test_orchestrator_binding.py tests/unit/application/chatbot`. 범위와 연동이 같으면 다섯 profile의 `Binding.visible()` 이름 목록이 같은지, 프로젝트 없는 턴에서 knowledge가 숨는지 확인합니다
- 되돌리기: revert 한 번입니다. workspace profile에 knowledge 탐색이 생기지만 `requires_projects`가 프로젝트 없는 턴에서 숨깁니다

### 5. 그래프 하나와 턴마다 고르는 모델

- 바꾸는 것: `runner.py`, `builder.py`, `runtime.AgentContext`, `orchestrator/model.py`. 노드가 `runtime.context.profile`에서 모델과 프롬프트 이름을 읽습니다
- 검증: `uv run pytest tests/unit/infrastructure/agent/chatbot tests/unit/infrastructure/llm`. 새 테스트로 두 가지를 확인합니다. 하나는 승인 interrupt가 남은 checkpoint를 profile이 바뀐 재개 요청으로 같은 그래프에서 재개하는 것입니다. 다른 하나는 profile마다 다른 모델 옵션으로 호출되고 클라이언트가 옵션 키로 재사용되는 것입니다
- 되돌리기: revert 한 번입니다. checkpoint 모양은 바뀌지 않습니다

### 6. 기본 지시문과 안내 절

- 바꾸는 것: `prompts.yml`을 나눕니다. `DelegationSpec`에 맡김 구조의 기본 지시문 이름을 더하고, `OrchestratorSpec.prompt`는 안내 절 이름을 가리킵니다. 모델 노드가 둘을 합칩니다. Langfuse 추적은 기본 지시문에 잇고, 안내 절 이름은 metadata로 남깁니다. `scripts/register_prompts.py`의 등록 대상도 바꿉니다
- 검증: `uv run pytest tests/unit/infrastructure/config tests/unit/infrastructure/agent/chatbot/test_orchestrator_prefix.py tests/unit/infrastructure/llm`. Stable 부분이 기본 지시문 머리와 안내 절이고, 슬롯 뒤가 PerRun인지 봅니다. `meeting`과 `review`의 렌더된 지시문이 다른지, 기본 지시문 본문이 안내 절에 다시 나오지 않는지(중복 검사 테스트)도 봅니다
- 되돌리기: revert 한 번입니다. Langfuse에 새 이름을 등록했다면 옛 이름도 지우지 않고 남겨 둡니다

### 7. 상황 블록

- 바꾸는 것: `context/situation.py`(신규), `orchestrator/model.py`. 접은 이력에서 이번 턴 사람 메시지 바로 앞에 끼웁니다. 재개 조각과 같은 턴의 다음 왕복에서도 같은 자리입니다
- 검증: `uv run pytest tests/unit/infrastructure/agent/chatbot`. 새 테스트로 세 가지를 확인합니다. 블록이 지난 턴 이력 뒤, 이번 사람 메시지 앞에 있는지 봅니다. 모델 노드가 돌려준 state의 `MESSAGES`에 블록이 없는지 봅니다. `requestedAt`이 없으면 시각 줄이 빠지는지 봅니다. 기존 prefix 테스트는 지도가 이력 앞에 있는 것을 그대로 확인합니다
- 되돌리기: revert 한 번입니다

### 8. 보조 블록 두 소스

- 바꾸는 것: `context/sources/`(신규), 정책의 `context_sources`와 profile `context`, 기동 검사(없는 소스 이름이면 기동이 막힘), `speakerAssigned` 파싱
- 검증: `uv run pytest tests/unit/infrastructure/agent/chatbot tests/unit/infrastructure/server tests/unit/application/chatbot`. 회의 중 소스가 마지막 줄 N개만, 글자 상한 안에서 싣는지 봅니다. 검토 소스가 `speakerAssigned`가 없으면 화자 수 줄을 빼는지 봅니다. 노트 조회가 턴 안에서 한 번뿐인지(턴 캐시) 봅니다
- 되돌리기: revert 한 번이면 됩니다. 정책에서 profile의 `context`를 비우는 것만으로도 블록이 빠집니다

### 8b. 화면에 나가는 글의 번호표 정리

- 바꾸는 것: `ChatReferences`에 번호별 화면용 이름을 더해 번호를 매기는 자리(지도 렌더, 도구 결과)가 이름을 같이 기록한다. state로 저장·복원도 같이 한다. `citation_marks`에 맨 번호를 이름으로 바꾸는 함수와 스트림용 꼬리 붙잡기를 더한다(번호표에 있는 번호만). `stream/events.py`의 답·진행 줄, `tools/plan.py`·`rendering/plan.py`의 할 일 이름과 완료 줄, `orchestrator/model.py`의 저장용 답(`TURN_CONTENT`)이 이 장치를 지난다. 바꾼 횟수를 `TurnMetrics`에 센다
- 검증: `uv run pytest tests/unit/infrastructure/agent/chatbot tests/unit/application/chatbot`. 맨 번호가 이름으로 바뀌는지, 번호표에 없는 「N95」·「E2E」가 남는지, 조각으로 나눈 스트림이 한 번에 바꾼 결과와 같은지, 이름을 모르는 번호가 종류 이름으로 바뀌는지, 다음 턴에도 이름이 복원되는지 확인한다
- 되돌리기: revert 한 번. 저장 데이터는 state의 번호표 이름 칸 하나이고, 옛 checkpoint에는 없어 종류 이름으로 바뀐다

### 9. 바꾼 뒤 측정과 강도 조정

- 바꾸는 것: 먼저 `9559bdf`에서 판 실험 워크트리로 기준선을 잽니다(`python -m benchmarks run`, `kind: baseline`, chat-agent-pool-201, `--paid`와 정의의 `max_usd`는 그때 사용자 승인). 그다음 이 브랜치로 같은 정의를 `comparison`으로 돌립니다. 이어서 복제 케이스를 `noteStates`를 회의 중·검토로 바꿔 돌립니다(`benchmarks/chat/` 케이스 확장). `meeting` 강도는 지금 값과 한 단계 낮은 값을 비교합니다. 되돌리는 신호를 넘지 않는 쪽으로 `profiles.yml`의 값과 근거 주석을 고칩니다. 결과를 `docs/issues/APP-928-state-context-layers/docs/measurement.md`에 적습니다
- 검증: 기준선과 같은 회차 수입니다. 정답 여부는 판정 모델 두 계열로 가르고, 둘이 엇갈린 턴은 따로 둡니다
- 되돌리기: 정책 값만 바꾸므로 revert 한 번입니다

## 마지막 관문

9단계 뒤 APP 워크트리에서 `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`를 한 번 통째로 돌립니다. `-m`을 따로 주지 않습니다. 주면 `not eval`이 풀려 과금되는 eval이 같이 돕니다.

계약 사본(`contracts/specs/openapi3-ai.yml`)은 2단계에서 docs spec 브랜치에 같이 올렸다(`tests/contracts.py`의 관례). 그래서 계약 대조는 `DOCS_CONTRACT_REF=origin/docs/app-928/state-context-layers`로 돌린다. 마감 뒤에는 `origin/docs/pro-56/specs`, 프로젝트가 `main`에 들어간 뒤에는 기본값으로 돈다.

APP → PRO는 PR 없이 squash하므로 이 관문이 그 병합의 유일한 검사입니다. PRO → `dev` PR의 CI가 그다음 그물입니다.

## 안 하는 것

- R2(노트 정리 현황) 경로로 검토 소스의 자료를 바꾸는 일: APP-927이 배포된 뒤 후속 이슈로 엽니다. 이 이슈는 그 경로를 기다리지 않습니다. 그때 `chat/guide/review` 안내 절과 예시에 담당·기한이 빈 항목 수와 남은 검토 항목 수를 같이 넣습니다(블록과 지시문을 한 커밋에서)
- 새 내부 읽기 경로에 `turnId`와 `requestedBy`를 싣는 일: APP-929
- 지도(`TurnMap`)의 자리와 내용 변경: 지도는 그대로 이력 앞에 둡니다
