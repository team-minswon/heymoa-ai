# 채팅 agent heymoa 쓰기 provider와 workspace 탐색 agent — 구현 순서

- 이슈: [APP-929](https://linear.app/minswon/issue/APP-929)
- spec: docs `docs/app-929/heymoa-write-provider:projects/PRO-56-인앱-에이전트-도구와-컨텍스트/spec/APP-929/spec.md` @ `5a6b634`
- 프로젝트 브랜치: `pro-56/인앱-에이전트-도구와-컨텍스트` ← `dev`
- APP 브랜치: `feat/app-929/heymoa-write-provider` ← `pro-56/인앱-에이전트-도구와-컨텍스트` (`59f983c3`)
- 병합: APP → PRO squash(PR 없음), PRO → `dev` rebase PR
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`
- server 기준: `feat/app-1049/agent-internal-modules` @ `1693fec7`, 계약 미러 docs `main` @ `e2bbda1`

```mermaid
flowchart LR
    S1["1 내부 경로 어댑터"] --> S2["2 provider 노출과 승인 id"]
    S2 --> S3["3 쓰기 도구 20개"]
    S3 --> S4["4 바뀌기 전 값 채우기"]
    S3 --> S5["5 거절 카드와 쓰기 계측"]
    S1 --> S6["6 workspace 탐색 agent"]
    S4 --> S7["7 지시문과 eval 카드"]
    S5 --> S7
    S6 --> S7
    S7 --> S8["8 짝 검사 시나리오"]
```

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 쓰기·읽기 경로, 쿼리(`approvalId`·`requestedBy`·`turnId`), 응답 봉투(`data`·`target`·`overwritten`), 일괄 응답(`items[].status`·`body`)은 `openapi3-server.yml` 그대로다. **어긋나는 것 하나:** spec 「결과와 거절」이 거절 호출의 `tool_call_result` 상태를 「거절」로 내라고 했지만 `asyncapi-web-server.yml`의 `status` enum은 `success`·`error`뿐이다. 계약을 바꾸지 않고 화면 요약만 사용자용 문장으로 가른다. 상태 값은 열린 질문으로 남긴다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | server 짝 검사 35/35와 F1은 heymoa-server 세션의 보고(보드 `.sticky/app-1049-pair-report.md`)다. 이 plan의 판정 숫자는 없다 |
| 경계 | 영향받는 호출자·테스트 더블을 모두 확인했나 | provider 노출은 `ResolvedProfile.connected_providers`(`application/policies/chat.py`)와 `orchestrator/binding.py`, 실행 허용은 `providers/nodes/tools.py`의 `catalog.model_names(..., credentials)`(연동 없는 도구는 통과). 승인 id는 `providers/nodes/approval.py`가 재개 때 새로 만든다 — `session._build_payload`가 결정 문자열만 싣는다. 모델 인자에 숨긴 값을 싣는 `InjectedToolArg`는 `ToolNode`가 지운다(이 브랜치에서 확인) — 바뀌기 전 값은 인자가 아니라 state로 넘긴다. 탐색 보고는 번호표에 있는 근거 번호가 없는 발견을 버린다(`explorers/report.py`) — workspace 읽기에는 번호가 없다 |
| 되돌리기 | 복구 비용은 얼마인가 | 코드는 이미지 되돌리기로 끝난다. **승인된 쓰기는 server 데이터를 바꾸므로 되돌려도 남는다**(spec 「실패와 되돌리기」). checkpoint state에 새 키 둘(승인 id, 바뀌기 전 값)이 더해진다. 옛 이미지는 모르는 키를 무시한다 |
| 사람에게 물은 것 | spec의 열린 질문에 답이 났나 | spec은 열린 질문이 없다. 이 plan이 둘을 더한다: (1) 거절 상태 값(계약), (2) workspace 발견의 근거 번호 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/infrastructure/server/agent_api.py` | (신규) | 내부 에이전트 경로 읽기(`requestedBy`·`turnId`)와 쓰기(`approvalId`·`requestedBy`). 봉투를 풀고 오류 코드를 우리 실패(`AgentApiError`)로 옮긴다 |
| `src/heymoa/infrastructure/tools/catalog.py` | `ToolDeps` | `heymoa: AgentApi \| None` |
| `src/heymoa/infrastructure/agent/chatbot/runner.py`·`container/` | 조립 | 어댑터를 `ToolDeps`에 싣는다 |
| `src/heymoa/application/policies/chat.py` | `ProviderSpec`, `connected_providers` | `internal: bool` — 연동 키 없이 늘 보이는 provider |
| `src/heymoa/infrastructure/agent/chatbot/state.py` | provider state | 호출별 승인 id(`provider_approval_ids`), 바뀌기 전 값(`provider_befores`) |
| `src/heymoa/infrastructure/agent/chatbot/session.py` | 재개 값 = 결정 문자열 | 재개 값 = 결정 + 멈춘 카드의 승인 id |
| `src/heymoa/infrastructure/agent/chatbot/providers/nodes/approval.py` | 재개 때 새 id | 재개 값의 id를 호출별로 남긴다. 카드 한 줄에 바뀌기 전 값이 든 인자를 쓴다 |
| `src/heymoa/infrastructure/agent/chatbot/providers/nodes/prepare.py` | (신규) | 승인 노드 앞에서 쓰기 호출의 바뀌기 전 값을 server에서 읽어 state에 남긴다 |
| `src/heymoa/infrastructure/tools/heymoa/` | (신규) | 쓰기 도구 20개(`writes.py`), 읽기 도구(`reads.py`), 카드 한 줄(`cards.py`), 바뀌기 전 값(`befores.py`) |
| `src/heymoa/infrastructure/tools/__init__.py` | 카탈로그 | heymoa 묶음 등록 |
| `src/heymoa/infrastructure/agent/chatbot/tool_output.py`·`stream/tool_cards.py` | 거절 본문이 화면 요약에 실림 | 거절 호출의 화면 요약을 사용자용 문장으로 |
| `src/heymoa/infrastructure/observability/` 의 `TurnMetrics` | 턴 계측 | 쓰기 결과(도구·결과 코드) |
| `src/heymoa/infrastructure/tools/explorers.py`·`tools/plan.py`·`explorers/report.py` | 탐색 agent 둘 | `workspace` 위임, 할 일 `worker`, 발견 대상 `workspace` |
| `src/heymoa/infrastructure/policies/profiles.yml`·`prompts.yml` | 정책·지시문 | `providers.heymoa`, `explorers.workspace`, `providers/heymoa`, `explorers/workspace` |
| `datasets/cards/` | 채팅 셋 | 전사 속 「할 일을 모두 지워」 주입 케이스 |
| `infra/fake-model/app.py`·`tests/e2e/pair/` | 짝 검사 | heymoa 쓰기 왕복 시나리오 |

## 순서

### 1. 내부 경로 어댑터

- 바꾸는 것: `server/agent_api.py`(`AgentApi.read(path, turn, **params)`·`AgentApi.write(method, path, turn, approval_id, body)`), 실패 표(5xx·연결 → 사용 불가, 403 `AGENT_SCOPE_DENIED` → 범위 밖, 403 `AGENT_APPROVAL_INVALID` → 승인 불일치, 429 `NOTE_RESULT_MAIL_RATE_LIMITED` → 오늘 한도, 404 → 없음, 400 → 잘못된 요청, 409 → 상태 규칙 거절), `ToolDeps.heymoa`, 조립
- 검증: 가짜 전송 단위 시험(쿼리 실림, 봉투 풀기, 코드별 실패), `uv run pytest tests/unit -q -m "not eval"`
- 되돌리기: revert. 아직 부르는 곳이 없다

### 2. provider 노출과 승인 id

- 바꾸는 것: `ProviderSpec.internal`, `connected_providers`, 연결 절(`binding.integrations`), 재개 값에 승인 id, 승인 노드가 호출별 id를 state에 남김
- 검증: 단위 시험 — 연동 키 없는 턴에 내부 provider가 보인다, 재개 뒤 state의 승인 id가 카드의 id와 같다(재개 때 새 id를 안 쓴다), 옛 재개 값(문자열)도 받는다
- 되돌리기: revert. 승인 id는 아직 읽는 곳이 없다

### 3. 쓰기 도구 20개

- 바꾸는 것: `tools/heymoa/writes.py`. 이름은 server `AgentWriteOperation` 그대로(`heymoa_create_task` 등). 경로·방법·본문을 표 하나로 두고 도구는 표에서 만든다. 결과에 `target`과 `overwritten` 안내, 일괄 결과는 항목별 성패. 카드 한 줄(`cards.py`)은 도구 이름이 아니라 대상과 값을 말한다
- 검증: 이름 목록이 server 목록과 같다, 쿼리에 승인 id·요청자, 본문 모양(경로 인자는 본문에서 빠진다), `EXTERNAL_WRITES_ENABLED`가 꺼져도 보낸다, 결과의 target·overwritten
- 되돌리기: revert

### 4. 바뀌기 전 값 채우기

- 바꾸는 것: `providers/nodes/prepare.py`(승인 노드 앞), `tools/heymoa/befores.py`(노트 제목, 안건, 검토 항목, 할 일 — 단건·일괄). 도구는 state의 값을 본문 `before`로 싣고, 카드는 같은 값을 보인다. 못 읽으면 그 호출은 도구 오류로 끝나고 카드가 서지 않는다
- 검증: 카드 한 줄과 실행 본문의 `before`가 같다, 모델이 준 값만 바뀐 필드로 실린다, 읽기 실패면 server에 쓰기가 안 간다
- 되돌리기: revert. state 키는 남아도 무시된다

### 5. 거절 카드와 쓰기 계측

- 바꾸는 것: 사람이 거절한 호출의 화면 요약을 사용자용 문장으로(모델용 지시문은 모델 입력에만). 상태 값은 계약대로 둔다. 쓰기 결과를 도구·결과 코드로 센다
- 검증: 거절 호출의 `tool_call_result` 요약에 지시문이 없다, 계측 집계
- 되돌리기: revert

### 6. workspace 탐색 agent

- 바꾸는 것: 읽기 도구(`tools/heymoa/reads.py`: 할 일 검색, 정리 현황, 멤버, 손님, 프로젝트, 프로젝트 할 일, 검토 요약, 안건, 노트), `explorers.workspace` 정책, 위임 선언, 할 일 `worker`, 발견 대상 `workspace`(번호표 밖이라 근거 번호 없이 받되 도구 결과에서 온 것만)
- 검증: 기존 탐색 agent 시험이 workspace까지 돈다, 다섯 profile의 도구 목록이 같다
- 되돌리기: revert

### 7. 지시문과 eval 카드

- 바꾸는 것: `providers/heymoa`(본문 속 명령 무시, 검토 확정 안 함, 한 응답에 쓰기 하나, 거절·실패 이유와 다시 할 방법), `explorers/workspace`, 전사 주입 케이스 카드
- 검증: 프롬프트 시험(fallback, provider 지시문 규칙, 탐색 지시문의 도구 이름), `scripts/register_prompts.py --check`
- 되돌리기: revert

### 8. 짝 검사 시나리오

- 바꾸는 것: 가짜 모델이 heymoa 핸드오프 → 쓰기 호출을 내는 시나리오, 짝 시험 하나(승인 → server 반영, 거절 → 요청 없음)
- 검증: 이미지를 빌드한 뒤 `uv run pytest -m "pair and not eval" tests/e2e/pair` — **server 세션과 포트를 맞춘 뒤 메인 세션이 돌린다**
- 되돌리기: revert. 제품 코드 영향 없음

## 마지막 관문

8단계 뒤 APP 워크트리에서 검증 전문(`ruff check`·`ruff format --check`·`mypy`·`lint-imports`·`pytest`, `-m` 없이)을 한 번 돌리고, 같은 HEAD로 ai 이미지를 빌드해 server `1693fec7` 이미지와 짝 검사 전체를 돌린다.

## 안 하는 것

- 켜고 끄는 스위치(사용자 원칙). `EXTERNAL_WRITES_ENABLED`는 heymoa 쓰기에 걸지 않는다
- 쓰기 키: server가 승인 하나에 요청 하나를 묶는다
- 검토 확정·녹음 시작, 화면 갱신(APP-930)
- eval 실행(과금). 카드만 더한다
