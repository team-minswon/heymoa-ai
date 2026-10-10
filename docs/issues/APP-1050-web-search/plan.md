# 채팅 agent 웹 검색 도구 — 구현 순서

- 이슈: [APP-1050](https://linear.app/minswon/issue/APP-1050)
- spec: docs `docs/app-1050/web-search:projects/PRO-56-인앱-에이전트-도구와-컨텍스트/spec/APP-1050/spec.md` @ `be3f05e`
- 프로젝트 브랜치: `pro-56/인앱-에이전트-도구와-컨텍스트` ← `dev`
- APP 브랜치: `feat/app-1050/web-search` ← `pro-56/인앱-에이전트-도구와-컨텍스트`
- 병합: APP → PRO squash(PR 없음), PRO → `dev` rebase PR
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

**선행 APP-928.** 이 브랜치는 APP-928이 PRO에 squash되기 전의 PRO(`5e77ed79`)에서 팠다. 첫 커밋은 이 plan 하나다. APP-928이 들어오면 구현 전에 PRO 위로 rebase한다. 1단계부터는 APP-928의 도구 카탈로그 한 벌·`chat/base`·화면 정리 장치 위에서 짠다.

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. 단계 카드는 기존 `tool_call_start`의 `tool`·`summary`(docs `contracts/agent-chat-flow.md`)를 쓰고, web은 `summary`를 그대로 그린다(heymoa-web `components/chat/chat-thread.test.tsx`의 프레임). 답의 링크는 web `components/chat/markdown.tsx`가 새 창 링크로 그린다. 도구 계약 이름 `web.search`는 모델에게 `web_search`로 보인다(`tools/spec.py`의 `MODEL_NAME_PATTERN`) |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | spec 「문제」의 두 표는 이 세션에서 잰 것이다. 스트리밍 표는 질문 하나·한 번, 엔진 표는 8문항·엔진마다 1회라 엔진 확정 근거로는 모자라다. spec도 측정 단계에서 확정한다고 적었다(6단계) |
| 경계 | 영향받는 호출자·테스트 더블을 모두 확인했나 | 오케스트레이터 직결 도구는 지금 맡김을 켜면 비어 있다(`application/policies/chat.py`의 `ResolvedProfile.direct_tools`). 웹 묶음을 늘 넣으면 `builder.py`가 맡김을 켠 그래프에도 직결 갈래(`branches/direct_tools.py`)를 단다. 탐색 보고의 `exhausted`는 지금 `branches/explore.py`의 두 수집 노드에서 버려진다 — 턴 맥락(`runtime.py`의 `AgentContext`)에 남겨야 한다. 모델 호출은 Responses API다(`llm/models.py`의 `use_responses_api=True`). 짝 검사 가짜 모델은 `/v1/responses`만 받고 서버 도구를 모른다(`infra/fake-model/app.py`) |
| 되돌리기 | 복구 비용은 얼마인가 | 저장 데이터가 없다. 이미지를 되돌리면 끝난다. 다만 웹 검색 결과는 도구 결과로 checkpoint 이력에 남는다(`limits.history`가 지난 턴 결과를 한 줄로 접는다). 되돌린 이미지는 모르는 도구 이름의 지난 결과를 이력의 글로만 읽는다 — 3단계에서 옛 이미지로 그 checkpoint를 재개하는 시험을 둔다 |
| 사람에게 물은 것 | spec의 열린 질문에 답이 났나 | 셋 다 측정으로 정하기로 spec이 미뤘다. 도구 안 모델은 1단계 시작값을 `openai/gpt-6-luna` low로 두고(강도 medium 이하 규칙), 6단계에서 더 싼 후보와 견준다. 결과 모양은 출처별 발췌로 시작하고 6단계 결과로 요약 단락 여부를 정한다. 새 셋 구성은 5단계에서 만든다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/application/policies/chat.py` | 채팅 정책. `direct_tools()`는 맡김이면 빈 값 | 웹 검색 정책 모델(도구 안 모델·강도, 엔진·모드, 결과 수, 턴당 검색 수, 검색어 길이 상한). `direct_tools()`가 맡김과 상관없이 웹 묶음을 넣는다 |
| `src/heymoa/infrastructure/policies/profiles.yml` | 채팅 정책 값 | 웹 검색 절과 근거 주석 |
| `src/heymoa/infrastructure/llm/web_search.py` | (신규) | 게이트웨이에 한 번 묻는 어댑터. 작은 모델 + `openrouter:web_search`, 응답의 `url_citation`과 비용을 돌려준다. `llm/`에 두는 이유: 모델을 부르는 바깥 경계라서다(`llm/decisions.py`와 같은 자리) |
| `src/heymoa/application/interfaces/web_search.py` | (신규) | 웹 검색 port와 결과 DTO(출처: 제목·URL·발췌, 비용). 도구가 아는 것은 port다. 구현은 위 어댑터 |
| `src/heymoa/application/services/chat/web_gate.py` | (신규) | 문(`reason`과 이번 턴 탐색 판정), 턴당 상한, 검색어 검사(내부 번호·참여자 이름·길이). 정책 값을 읽는 검사라 application에 둔다(`writing-code`의 기준선 3). 도구는 이 판정을 부르기만 한다 |
| `src/heymoa/infrastructure/runtime.py` | 턴 맥락 | 이번 턴의 「못 찾고 더 찾을 곳 없음」 하위 질문과 웹 검색 횟수 |
| `src/heymoa/infrastructure/agent/chatbot/branches/explore.py` | 보고를 읽고 `exhausted`를 버림 | 두 수집 노드가 `missing`·`exhausted`를 턴 맥락에 남긴다 |
| `src/heymoa/infrastructure/tools/web.py` | (신규) | `web.search` 도구 선언: 인자(`query`·`reason`), `web_gate` 호출, port 호출, 결과 줄, 카드 요약. 참여자 이름은 턴의 조회 창구(`AgentContext.sources`, 턴 안 캐시)로 범위 회의 전사 줄의 지정된 화자에서 읽는다 |
| `src/heymoa/infrastructure/tools/catalog.py` | 도구 카탈로그 | 웹 묶음 등록 |
| `src/heymoa/infrastructure/container/` | 조립 | 웹 검색 어댑터를 도구 의존(`ToolDeps`)에 싣는다 |
| `src/heymoa/infrastructure/observability/` 의 `TurnMetrics` | 턴 계측 | 웹 검색 호출·막힘(이유별)·비용 |
| `src/heymoa/infrastructure/policies/prompts.yml` | `chat/base`·`chat/scoped` | 웹 검색 절(문 두 경우, 검색어 규칙, 답에서 회의·웹 구분, 링크, 못 찾음 문장). 진행 줄 절은 그대로 |
| `infra/fake-model/app.py` | 짝 검사 가짜 모델 | 서버 도구가 실린 요청에 정해진 발췌와 `url_citation`으로 답한다 |
| `tests/e2e/pair/test_chat_lane.py` | 채팅 짝 검사 | 탐색 보고가 다 못 찾음 → 웹 검색 → 링크 답 시나리오 |
| `datasets/cards/` · `datasets/samples/` | 채팅 셋 | 웹이 필요한 질문 셋(약 20) 카드와 표본 |
| `benchmarks/chat/` | 채팅 측정 | 기록에 웹 호출·이유·막힘·비용·답 링크, 보고서 지표 |

## 순서

### 1. 웹 검색 어댑터와 정책

- 바꾸는 것: 정책 모델과 `profiles.yml` 절, `application/interfaces/web_search.py`, `llm/web_search.py`. 시작 전에 LangChain의 Responses API가 `{"type": "openrouter:web_search", …}` 도구를 그대로 넘기고 응답의 `url_citation` 주석을 내주는지 context7 문서와 실제 호출 한 번으로 확인한다. 안 되면 어댑터는 기존 게이트웨이 HTTP 클라이언트로 직접 부른다(어느 쪽인지 커밋 본문에 남긴다)
- 검증: 어댑터 단위 시험(가짜 전송으로 주석 → 출처, 주석에 없는 URL은 버림, 비용 읽기, 시간 초과·오류 → 우리 오류), `uv run pytest tests/unit -q -m "not eval"`
- 되돌리기: 이 커밋만 revert. 아직 아무도 안 부른다

### 2. 탐색 보고의 판정을 턴 맥락에 남기기

- 바꾸는 것: `AgentContext`에 두 칸, `branches/explore.py` 두 수집 노드
- 검증: 단위 시험 — `exhausted`이고 `missing`이 있으면 남고, `confirmed`·`partial`만이면 안 남는다. 할 일 수집과 단독 수집 둘 다
- 되돌리기: revert. 읽는 곳이 아직 없다

### 3. `web.search` 도구와 직결 등록

- 바꾸는 것: `services/chat/web_gate.py`(판정 단위 시험 먼저), `tools/web.py`, 카탈로그 등록, `direct_tools()`, 조립, 계측
- 검증: spec 성공 기준의 단위 시험 다섯(다섯 profile·맡김 켬·끔에서 같은 이름, 문 두 경우와 막힘, 검색어 검사 셋, 턴당 상한, 출처는 주석에서만). 카드 `summary` 모양. 맡김을 켠 그래프에 직결 갈래가 생겨도 기존 그래프 시험이 그대로 통과. 웹 결과가 남은 checkpoint를 웹 도구 없는 그래프로 재개하는 시험
- 되돌리기: revert하면 도구가 목록에서 빠진다. 지난 턴 결과는 이력 글로만 남는다

### 4. 지시문

- 바꾸는 것: `chat/base`·`chat/scoped` 웹 검색 절, 도구 설명. spec 「화면에 나가는 문장」 표의 모델 몫
- 검증: 프롬프트 렌더 시험(겹치는 본문 없음 시험이 그대로 통과), `scripts/register_prompts.py` 건조 실행
- 되돌리기: revert. 캐시 접두사가 바뀌는 커밋이라 6단계 측정은 이 뒤에서만 잰다

### 5. 짝 검사와 새 셋

- 바꾸는 것: 가짜 모델의 서버 도구 응답, 짝 시나리오 하나, 새 셋 카드·표본(웹이 필요한 질문, 회의와 웹을 함께 써야 하는 질문, 웹이 필요 없는 대조 질문), 벤치마크 기록·지표
- 검증: ai 이미지를 다시 빌드한 뒤 `uv run pytest -m "pair and not eval" tests/e2e/pair` 전체, `uv run pytest -m "benchmark and not eval"`
- 되돌리기: revert. 제품 코드에는 영향 없다

### 6. 측정

- 바꾸는 것: 코드 없음. `exp/app1050-*` 워크트리에서 띄운다. 같은 시각에 함께 띄운다
  - 새 셋: Parallel(fast) · Exa(auto) 두 조건(`overrides`로 엔진만 바꿈), 도구 안 모델 후보 비교
  - 기존 `chat-agent-pool-201`: 기준선(PRO, 웹 없음)과 후보
- 검증: spec 「측정」 표의 다섯 줄을 채운다. 엔진·도구 안 모델 값을 정책에 확정하는 커밋을 따로 둔다(주석에 근거)
- 되돌리기: 확정 커밋만 revert

## 마지막 관문

6단계의 확정 커밋 뒤 APP 워크트리에서 검증 전문(`ruff check`·`ruff format --check`·`mypy`·`lint-imports`·`pytest`, `-m` 없이)을 한 번 통째로 돌리고, 같은 HEAD로 ai 이미지를 빌드해 짝 검사 전체를 다시 돌린다. APP → PRO는 PR 없이 squash하므로 이 둘이 병합 전 유일한 검사다.

## 안 하는 것

- 웹 출처 카드·칩: spec 「범위 밖」, APP-607과 겹치는지 본 뒤 후속
- 페이지 전문 읽기 도구
- 켜고 끄는 스위치: 두지 않는다(사용자 결정). 기존 맡김 스위치(`delegation.enabled`)를 걷는 일도 이 이슈가 아니다
- 탐색 agent에 웹 도구를 주는 일
