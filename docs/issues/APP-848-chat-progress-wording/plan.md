# 채팅 진행 표시의 사람 말과 빈 구간 채우기 — 구현 순서

- 이슈: [APP-848](https://linear.app/minswon/issue/APP-848) — 부모 [APP-605](https://linear.app/minswon/issue/APP-605)
- spec: docs `origin/docs/app-848/chat-progress-wording:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-848/spec.md` @ `14eef08`
- 프로젝트 브랜치: 없음 — PRO-48 코드 브랜치는 없고, 부모 APP-605 가 PR #237 로 `dev` 에 직접 들어갔다
- APP 브랜치: `fix/app-848/chat-progress-wording` ← `feat/app-605/agent-lane` (`440a13a9`, dev `8ad9e742` 와 같은 트리로 맞춘 뒤)
- 병합: APP-848 → `feat/app-605/agent-lane` 은 PR 없이 squash(`merge-worktree.sh`). 부모 브랜치 → `dev` 는 APP-605 를 내릴 때 PR(#237 과 같은 길)
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. `asyncapi-web-server.yml` 의 `tool_call_start.summary` 는 UI 표시용 한 줄, `thinking_delta.text` 는 문자열이다(우리 모델 `presentation/schemas/events.py`). 이벤트 종류·필드는 그대로이고 진행 줄이 위임 묶음마다 최대 둘 늘고 단계 줄은 준다. server 는 진행 줄마다 THINKING 행, 단계 줄마다 TOOL 행을 저장한다(`AgentChatEventParser.kt`·`TurnRows.kt`) — 행 수만 바뀌고 모양은 같다. `headline` 은 모델에게 주는 우리 도구 스키마의 칸이라 server·web 계약 밖이다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 단계 줄 34개 중 번호 3·「걸음」 17·「명제」 6, 숨기면 13개는 Langfuse trace 셋의 도구 호출을 `ToolCatalog.summarize_call` 에 다시 넣어 코드로 셌다. 보고 구간 초는 trace 의 모델 호출 시작·끝 시각이다. 탐색 worker 지시문의 독자 모순은 `prompts.yml` 의 `explorers/meetings` 첫 단락과 규칙 절을 직접 읽었다. THINKING 행 실물은 안 열었다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 진행 줄은 `stream/events.py` 의 `_settle_answer`·`_flush_narration`·`_todo_progress`, 단계 줄은 `stream/tool_cards.py` 의 `started_events` 가 만든다. 숨김은 `runner._is_hidden_call` 이 `GraphEvents`·`ToolCards` 에 넘긴다. `goal` 을 화면에 싣는 자리는 `tools/explorers.py` 의 `summarize`·`target` 과 `rendering/plan.py` 의 `todo_line`, `tools/plan.py` 의 `_summarize` 다. 할 일은 그래프 상태(`PLAN`)에 남아 이전 대화의 할 일에는 `headline` 이 없다. 문구에 기대는 테스트는 `한 걸음`·`명제 찾기`·`명제 이력` 단언 6곳과 진행 이벤트를 보는 테스트 파일 14개다. 짝 검사 `tests/e2e/pair/test_knowledge_lane.py`·`latency.py` 가 진행 이벤트를 본다. 마이그레이션 없음 |
| 되돌리기 | 복구 비용은 얼마인가 | 커밋 revert 와 재배포로 끝난다. 이미 저장된 THINKING·TOOL 행은 그때 모양으로 남는다. 새 할 일에 `headline` 이 담긴 그래프 상태는 되돌린 코드가 모르는 키를 무시하면 그만이다(TypedDict 상태라 읽기만 다르다). 프롬프트는 운영 Langfuse 가 배포된 yml 을 따른다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 고정 진행 줄은 **위임 묶음(오케스트레이터 왕복 하나)마다 한 번**으로 여기서 정한다 — 탐색 넷이 함께 돌아도 「정리」 줄은 하나다. 남는 번호·내부 용어의 받아들일 선은 7단계에서 재고 사용자와 정한다. 7단계는 사용자가 최소 비용으로 하라고 해 20 케이스·채점 없이 돈다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/infrastructure/tools/spec.py`·`catalog.py` | 1단계 첫 커밋(`feat: 단계 줄로 낼 호출과 숨길 호출 분리`)이 `ToolSpec.step_line` 과 `ToolCatalog.shows_step` 을 더했다 | 그대로 쓴다. 꺼지는 도구가 위임 둘로 바뀐다 |
| `tools/explorers.py` | 위임 카드가 `goal` 을 싣는다 | 위임 선언이 단계 줄을 끈다. 위임 카드 문구·칩 함수는 지운다 |
| `tools/transcripts.py`·`proposals.py`·`knowledge_graph.py`·`linear/__init__.py`·`linear/options.py`·`github.py` | 첫 커밋이 이어 읽기·항목 열기·선택지 조회를 숨기고 문구 함수를 지웠다. 「전사 검색」·「요약」 아닌 「정리된 결정·할 일 찾기」 | 다시 단계 줄로 낸다. 문구는 화면 말(스크립트·요약)로: 「스크립트 검색」·「연관 스크립트 읽기 · 시각」·「요약 찾기」·「요약이 바뀐 과정 보기」·「이어진 승인 지식 읽기」, 선택지 조회는 지금 문구로 되살린다 |
| `src/heymoa/infrastructure/agent/chatbot/runner.py`·`stream/events.py` | 첫 커밋이 카드 숨김(카탈로그)과 문장 버림(보고·핸드오프)을 갈랐다 | 그대로 쓴다 |
| `src/heymoa/infrastructure/agent/chatbot/stream/progress_lines.py` | (신규) | 고정 진행 줄을 언제 낼지 아는 작은 상태 객체. 탐색 worker 조각에서 보고 도구 이름을 처음 볼 때 「정리」 줄, 열린 위임이 모두 끝날 때 「답」 줄을 위임 묶음마다 한 번 |
| `src/heymoa/infrastructure/agent/chatbot/stream/wording.py` | (신규) | 화면에 나간 줄에서 번호표의 회의 번호 수와 내부 말(전사·명제·걸음·홉·후보 구간) 수를 세는 순수 함수. 글은 고치지 않는다 |
| `src/heymoa/infrastructure/tools/plan.py`·`rendering/plan.py`·할 일 상태 타입 | 계획 카드와 할 일 진행 줄이 `goal` 을 싣는다 | 할 일에 `headline`(필수). 화면에는 `headline` 만, 없는 이전 할 일은 「할 일」 |
| `src/heymoa/application/policies/chat.py`·`infrastructure/policies/profiles.yml` | 진행 문구 칸 없음. `chat.py` 는 이미 447줄 | `ChatPolicy` 에 고정 진행 줄 두 칸. 파일 쪼개기는 이 이슈 밖 |
| `src/heymoa/infrastructure/observability/metrics/metrics.py`·`report.py` | `narration_leaked` 등 | 화면에 나간 회의 번호 수·내부 말 수 두 칸 |
| `src/heymoa/infrastructure/policies/prompts.yml` | `explorers/*` 가 독자를 두 번 다르게 말한다. 계획 문장 길이 지시 없음. `chat/*` 의 `plan_write` 예시에 `headline` 없음 | 두 독자 분리, 「…할게요」 짧은 한 문장·화면 말 규칙, `headline` 규칙과 예시 |

## 순서

### 1. 단계 줄 — 도구 호출만, 화면 말로

- 바꾸는 것: 첫 커밋 위에 커밋 하나. 위임 둘만 단계 줄을 끄고 이어 읽기·항목 열기·선택지 조회를 되살린다. 단계 줄 문구를 스크립트·요약으로. 위임 카드 문구·칩 함수 삭제. 그 단언들
- 검증: `uv run pytest tests/unit/infrastructure/tools tests/unit/infrastructure/agent/chatbot -m "not eval" -q -n 4`. 위임만 부른 오케스트레이터 응답의 문장이 진행 줄로 나가고 보고·핸드오프만 부른 응답의 문장은 안 나가는 시험. trace 세 개의 호출 34개를 바뀐 선언에 넣어 단계 줄 31개와 그 문구를 **펼쳐 읽고** 「전사」·「명제」·「걸음」·회의 번호가 없는지 센다(trace 인자는 운영 회의 내용이라 scratch 에서만)
- 되돌리기: 이 커밋만 revert 하면 첫 커밋 상태

### 2. 할 일의 `headline`

- 바꾸는 것: `plan.py` 할 일 스키마·계획 카드, `rendering/plan.py` 할 일 진행 줄, 할 일 상태 타입. `chat/*` 지시문의 `plan_write` 예시에 `headline`(규칙 문장 손질은 4단계)
- 검증: `uv run pytest tests/unit/infrastructure/agent/chatbot tests/unit/infrastructure/tools tests/unit/infrastructure/config -m "not eval" -q -n 4`. 계획 카드·할 일 줄이 `headline` 만 보이는 시험, 이전 할 일이 「할 일」로 보이는 시험, strict 스키마 시험
- 되돌리기: 이 커밋만 revert

### 3. 고정 진행 줄

- 바꾸는 것: `chat.py`·`profiles.yml` 문구 두 칸, `progress_lines.py` 신규, `events.py` 가 `from_messages`(보고 도구 조각)와 위임 결과 뒤에서 부름, `runner.py` 가 정책을 넘김
- 검증: `uv run pytest tests/unit/infrastructure/agent/chatbot -m "not eval" -q -n 4`. 위임 하나·위임 넷·보고 없이 끝나는 위임에서 「정리」·「답」 줄이 묶음마다 한 번, 올바른 순서
- 되돌리기: 이 커밋만 revert

### 4. 지시문

- 바꾸는 것: `explorers/meetings`·`explorers/knowledge`(두 독자 분리, 「…할게요」 짧은 한 문장, 화면 말, 회의는 제목으로)와 `chat/note`·`chat/project`·`chat/workspace`·`chat/scoped`(첫 응답 문장·`headline` 규칙). 프롬프트 작성 절차(자료 확인 → 초안 → Codex 독립 리뷰 → 윤문 → 답 직접 읽기)
- 검증: `uv run pytest tests/unit/infrastructure/config -m "not eval" -q -n 4`. 지시문의 사용자용 예시에 회의 번호·내부 말이 없는지 grep
- 남는 것: 지시문의 「40자 안팎」은 정책 `profiles.yml` 의 `narration_chars` 와 같은 값이다. 모델에게 구체적인 길이를 줘야 잘림이 준다고 보고 두 곳에 둔다 — 상한을 바꾸면 지시문도 같이 바꾼다
- 되돌리기: 이 커밋만 revert. 운영 Langfuse 는 배포된 yml 을 따른다

### 5. 화면에 나간 말 감시

- 바꾸는 것: `wording.py` 신규, `events.py` 가 진행 줄·단계 줄을 낼 때 세어 콜백, `metrics.py`·`report.py` 두 칸, `runner.py` 연결
- 검증: `uv run pytest tests/unit/infrastructure/agent/chatbot tests/unit/infrastructure/observability -m "not eval" -q -n 4`. 번호가 든 진행 줄이 고쳐지지 않고 나가되 지표에 세어지는 시험
- 되돌리기: 이 커밋만 revert

### 6. 짝 검사

- 바꾸는 것: 진행 이벤트·단계 줄을 보는 짝 검사 기대값과 가짜 모델 대본이 어긋나면 그것만 고친다
- 검증: `heymoa-ai:local` 을 이 워크트리에서 다시 빌드한 뒤 `uv run pytest -m "pair and not eval" -q`
- 되돌리기: 이 커밋만 revert

### 7. 결과물 재기 (유료, 최소 비용)

- 바꾸는 것: 코드 없음. 채팅 벤치마크를 운영 모델로 **20 케이스만**(정의의 `max_cases`) 돌리고 **채점(판정 모델)은 돌리지 않는다**. 지표 합계만 보지 않고 **턴마다 화면에 나갈 줄(진행 줄·단계 줄·할 일 줄)을 순서대로 펼쳐 읽는다**
- 비용: 운영 채팅 한 턴이 $0.0035~0.0056(10-03 Langfuse trace 셋의 `totalCost`)이라 20 케이스는 약 $0.1, 탐색이 길어져도 $0.2 안이다. 실험 키 잔액 $7.77(10-03 OpenRouter `/key`). 프롬프트가 바뀌어 녹음 재생은 못 쓰고, 구독 모델로는 운영 모델의 지시 준수를 못 잰다. 사용자가 최소 비용으로 하라고 했다
- 검증: 읽은 결과와 지표를 사용자에게 보이고 받아들일 선을 정한다. 넘으면 4단계로 돌아간다
- 되돌리기: 해당 없음

### 8. 측정 뒤 반영 (10-03 사용자 지시)

7단계 결과(기준선 대 새 코드 20케이스: 번호·내부 말이 든 줄 143→15, 잘린 줄 69→7, 답 전 최장 무소식 중앙값 6.0→4.0초)를 읽고 고친 것이다.

- 계획 턴에서 할 일 목록이 없는 갱신을 빈 목록으로 읽어 「답을 쓰고 있어요」가 탐색 도중에 서던 것(`events.py` `_todo_progress`)
- 승인 지식 이어 읽기의 `looking_for` 가 단계 줄에 그대로 서는데 K 번호가 들던 것 — 칸 설명에 화면에 선다고 적는다. 감시 지표는 근거 번호 전부(`reference_numbers_shown`)로 넓힌다
- 보고 도구에 사용자용 결론 `headline` 칸. 할 일 진행 줄 끝(`settle` 이 `outcome` 을 옮김)과 계획 없는 위임의 결과(`ToolResult.outcome`)에서 진행 줄로 선다
- 할 일 목록과 완료 줄을 마크다운 번호 목록(`1.`)으로. 계획 카드는 계약상 한 줄(`계획 · 할 일 2개`)이라 목록은 진행 줄로 낸다(Codex 2회차 P1). 마크다운 파서로 번호를 확인하는 시험을 둔다
- 검증: 단위 시험(수정 전 실패 확인), 마지막 관문의 넷·짝

## 마지막 관문

1~6 단계가 끝나고 7단계 판정 전에 `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest` 를 한 번 통째로 돌린다(통합은 `TEST_POSTGRES_PORT=55441`). 짝 검사도 같은 때 한 번 더 돈다. 이 APP 은 부모 브랜치로 PR 없이 합쳐지므로, 부모가 `dev` 로 가는 PR 전까지는 **여기가 이 변경의 유일한 관문**이다.

## 안 하는 것

- 모델이 쓴 글을 코드가 고치는 것(결정적 치환) — 사용자가 거부했다. 단계 줄 문구는 도구마다 코드가 정한 문장이라 해당하지 않는다(사용자 확인)
- 시각화 레이어에서 모델을 다시 부르는 것 — 사용자가 거부했다
- 진행 줄을 답 말풍선 안에 보이기 — web 결정(spec 범위 밖)
- 같은 종류 단계 줄 묶기 — 카드·결과 짝이 깨진다
- `application/policies/chat.py`(447줄)·`observability/metrics/metrics.py`(396줄) 쪼개기 — 이 이슈와 바뀌는 이유가 다르다
- 승인 턴 저장 답 일치 — [APP-837](https://linear.app/minswon/issue/APP-837)
