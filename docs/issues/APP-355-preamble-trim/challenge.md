# 도구 프리앰블 축소 — 설계 반박

## 무엇을 봤나 <!-- challenger -->

`docs/issues/APP-355-preamble-trim/spec.md` 는 **템플릿 그대로다.** 107줄이 전부 플레이스홀더고
「지금 어떻게 생겼나」·「성공 기준」·「되돌리는 조건」에 채워진 글자가 하나도 없다. 그래서 반박 대상은
프롬프트에 실려 온 조사 결과와 이슈 경계로 잡았다. 아래 지적 중 성공 기준·되돌리는 조건에 관한 것은
"spec 이 틀렸다"가 아니라 "spec 이 아직 없다"는 뜻으로 읽으면 된다.

읽은 것은 프롬프트에 없던 자리 위주다. 프리앰블 문장이 **어디로 흘러 어디에 쌓이는가**를 따라갔다.

- `src/heymoa/infrastructure/agent/stream/events.py` — narration 이 사용자 사건이 되는 경로
- `src/heymoa/infrastructure/agent/stream/roles.py`, `.../agent/builder.py:34-37` — 누가 `narrates` 인가
- `src/heymoa/infrastructure/agent/providers/nodes/model.py:56-63` — narration 이 `TURN_CONTENT` 에 쌓인다
- `src/heymoa/infrastructure/agent/orchestrator/model.py:1-5, 58-61` — 프리앰블 노드를 안 만든 이유
- `src/heymoa/infrastructure/agent/session.py:77-95, 110-123` — 첫 출력 표시와 최종 본문
- `src/heymoa/infrastructure/observability/metrics.py:54-136, 170-180` — 무엇을 재고 무엇을 안 재나
- `src/heymoa/infrastructure/llm/prompts.py:48-64`, `scripts/register_prompts.py` — 런타임 원본이 어디인가
- `src/heymoa/infrastructure/config/prompts.yml`, `.../profiles.yml`, `.../llm/caching.py`

안 본 각도: LangGraph·OpenAI 쪽 문서(프리앰블 억제가 실제로 먹는지), Langfuse 에 지금 올라가 있는
`providers/*` 버전의 실제 본문.

## 반박 <!-- challenger -->

### 1. `prompts.yml` 을 고쳐도 런타임은 안 바뀐다. 원본은 Langfuse production 이다

- **갈래**: 호랑이
- **심각도**: 치명
- **무엇이 깨지나**: PR 이 병합되고 배포까지 끝나도 provider 프롬프트는 그대로다.
  `LangfusePrompts._resolve` (`prompts.py:56-64`) 가 `label="production"` 을 먼저 읽고, yml 은
  `fallback=` 인자로만 들어간다. Langfuse 에 `providers/linear` production 버전이 있는 한
  yml 본문은 **한 번도 안 읽힌다**. 반대로 Langfuse 가 2초 타임아웃으로 실패한 호출만
  새 문구를 쓴다. 같은 턴 안에서 두 문구가 섞일 수도 있다.
  바뀌게 하려면 `scripts/register_prompts.py` 를 사람이 손으로 돌려야 하는데, 그 순간
  이슈가 "코드 변경"에서 "수동 운영 절차"로 바뀐다.
- **근거**: `prompts.py:52-64`, `scripts/register_prompts.py:16-26, 44-50`.
  `_upsert` 는 다르면 `create_prompt(labels=["production"])` 로 **새 버전을 만들 뿐**이다.
- **어떻게 피하나**: 판단을 spec 이 명시적으로 해야 한다. (a) 이 이슈의 산출물이 yml 편집이 아니라
  "yml 편집 + register 실행"임을 성공 기준에 넣거나, (b) 애초에 Langfuse 쪽에서 프롬프트를 고치고
  yml 을 뒤따라 맞추는 순서로 뒤집는다. 지금 형태면 둘 다 아니다.
- **맞았다면 무엇이 관측되나**: 병합·배포 후 Langfuse `providers/linear` 의 production 버전 번호가
  그대로인데 지연·토큰 지표가 안 움직인다.

### 2. 줄이겠다는 "출력 토큰"을 재는 계기가 이 레포에 없다

- **갈래**: 호랑이
- **심각도**: 높음
- **무엇이 깨지나**: 성공 기준을 판정할 명령이 만들어지지 않는다. `TurnMetrics` 의 토큰 필드는
  `prefill_tokens`·`cache_read_tokens`·`cache_write_tokens`·`reasoning_tokens` 넷뿐이고
  (`metrics.py:91-96`), `record_usage` 는 `output_token_details` 에서 `reasoning` 만 꺼낸다
  (`metrics.py:134-136`). completion/output 토큰을 담는 필드도, 로그 포맷의 자리도 없다
  (`_emit` 의 포맷 문자열 `metrics.py:173-175`). 즉 **이 이슈가 줄이겠다는 값이 로그에 안 나온다.**
  Langfuse generation 에는 남지만 그건 호출 단위라 턴 단위 전후 비교가 아니고, 1번 때문에
  어느 프롬프트 버전으로 돈 호출인지도 섞인다.
- **근거**: 위 줄들. 레포 전체에서 `output_tokens` 라는 이름은 테스트에도 안 나온다.
- **어떻게 피하나**: 계기를 먼저 붙이거나(필드 하나 + 로그 필드 하나), 이 이슈의 목표를
  "출력 토큰 감소"가 아니라 관측 가능한 것 — 예를 들어 `first_token_ms` 나 `tools` 왕복 수 — 으로
  다시 쓴다. 못 재는 목표는 목표가 아니라 희망이다.
- **맞았다면 무엇이 관측되나**: spec 의 성공 기준 옆에 붙일 판정 명령을 쓰려는 순간 "Langfuse 를
  눈으로 본다" 말고 쓸 것이 없다.

### 3. 프리앰블을 없애면 `first_token_ms` 가 오히려 나빠진다 — APP-319 가 보던 그 지표다

- **갈래**: 호랑이
- **심각도**: 높음
- **무엇이 깨지나**: `mark_output()` 은 **비지 않은 `TextDelta` 에서만** 불린다
  (`session.py:85-88`). provider 의 계획 문장은 `_flush` 를 거쳐 `TextDelta` 가 된다
  (`events.py:82-83, 109-117`). 오케스트레이터가 핸드오프 앞에 문장을 못 뽑은 턴에서는
  **이 문장이 그 턴의 첫 출력**이었다. 없애면 첫 출력이 provider 왕복 전체 뒤로 밀린다.
  이슈의 근거가 "느린 턴은 도구를 2~7번 돌았고 대역의 86~99%가 첫 토큰 뒤"인데, 이 변경은
  그 "첫 토큰"을 뒤로 옮겨서 **분모를 바꾼다.** 총 지연이 조금 줄어도 TTFT 는 나빠지는 방향이고,
  사용자가 체감하는 것은 후자다.
- **근거**: `session.py:77-95`, `events.py:69-117`, `metrics.py:116-120`.
- **어떻게 피하나**: 성공 기준에 `first_token_ms` 를 **악화 금지 조건**으로 같이 건다.
  총 지연만 보면 이 이슈는 지표를 개선하면서 UX 를 나쁘게 만들 수 있다.
- **맞았다면 무엇이 관측되나**: 변경 뒤 `first_token_ms` 의 중앙값이 provider 를 태운 턴에서 올라간다
  (`total_ms` 는 내려가면서).

### 4. `narrates` 는 `providers.MODEL` 하나뿐이라, 줄인 만큼이 그대로 침묵 구간이 된다

- **갈래**: 호랑이
- **심각도**: 높음
- **무엇이 깨지나**: 도구가 도는 동안 사용자가 보는 **텍스트**는 이 문장뿐이다.
  `ROLES = NodeRoles(answers={orchestrator.MODEL}, narrates={providers.MODEL})`
  (`builder.py:34-37`). 나머지는 `ToolStarted`/`ToolFinished` 카드고, 카드 요약은
  도구 인자를 200자로 자른 것이다 (`events.py:33, 152-159`). `max_steps: 6`
  (`profiles.yml:26, 37`) 이므로 최악의 경우 여섯 왕복 동안 카드만 깜빡인다.
  더 나쁜 자리가 승인 게이트다. `ApprovalRequested` 가 뜰 때 사용자가 "왜 이걸 하려는지"를 읽는
  근거가 그 계획 문장이었다. 쓰기 도구는 승인을 타므로 GitHub·Linear provider 가 정확히 그 자리다.
  결정적으로 `orchestrator/model.py` 의 모듈 docstring 이 이렇게 적어 두었다 —
  "별도 프리앰블 노드가 없는 이유는, 핸드오프 앞에 흘리는 문장이 그 역할을 하고".
  **설계가 이 문장에 명시적으로 기대고 있다.** 그것을 빼면서 대체물을 안 두면 구조가 빈다.
- **근거**: `builder.py:34-37`, `orchestrator/model.py:1-5`, `events.py:109-117`,
  `session.py:115-117`, `profiles.yml:26, 37`.
- **어떻게 피하나**: "국면 전환에서만"의 국면을 모델의 재량이 아니라 **승인 게이트가 걸리는 호출**로
  못 박는다. 승인 앞 문장은 남기고 조회 도구 앞만 줄이는 쪽이 근거(routine tool call)와도 맞는다.
- **맞았다면 무엇이 관측되나**: 승인 카드가 뜬 턴의 SSE 에 `ApprovalRequested` 앞의 `TextDelta` 가
  없다. 또는 `_flush` 가 흘리는 버퍼가 빈 채로 끝나는 턴 비율이 오른다.

### 5. 그 문장은 화면 장식이 아니라 **저장되는 답의 일부**다

- **갈래**: 코끼리
- **심각도**: 높음
- **무엇이 깨지나**: provider 노드는 계획 문장을 `TURN_CONTENT` 에 **누적**한다
  (`providers/nodes/model.py:58-62`). 세션은 그 누적값을 `TurnFinished` 의 본문으로 내보내고,
  비어 있으면 `NO_ANSWER` 로 턴을 실패시킨다 (`session.py:119-123`). 즉 프리앰블을 줄이면
  **heymoa-server 에 저장되고 다음 턴 이력에 실리는 assistant 메시지 본문이 달라진다.**
  이슈는 이것을 "출력 토큰 절감"으로만 보고 있는데, 실제로는 대화 기록의 내용 변경이다.
  지난 대화를 다시 열었을 때 도구가 왜 돌았는지가 기록에서 사라진다.
- **근거**: `providers/nodes/model.py:56-63`, `session.py:110-123`.
- **어떻게 피하나**: spec 의 「걸쳐 있는 것」에 "저장 메시지 본문"을 한 줄 넣고, 줄어든 만큼
  `TURN_CONTENT` 가 비는 경계 케이스(모든 provider 호출이 무언으로 도는 턴)를 테스트 케이스로 넣는다.
  경계값 하나로 `NO_ANSWER` 가 나는지 아닌지가 갈린다.
- **맞았다면 무엇이 관측되나**: provider 만 태운 짧은 턴에서 `TurnFailed("답변을 만들지 못했습니다.")`
  가 나오거나, 저장된 메시지에서 도구 실행 설명이 사라진다.

### 6. 큰 항을 다 범위 밖으로 빼고 가장 작은 항만 건드린다

- **갈래**: 코끼리
- **심각도**: 높음
- **무엇이 깨지나**: 이 이슈가 손대는 것은 프롬프트 한 줄이 유도하는 **한 문장**이다. 넉넉히 잡아
  호출당 수십 토큰, 왕복 6번이면 수백 토큰. 같은 provider 는 `model: gpt-5, effort: medium`
  이고 (`profiles.yml:22-26, 34-37`) 이 자리의 지연은 reasoning 토큰과 왕복 수가 지배한다.
  그런데 추론 강도(APP-351)와 `max_steps` 는 둘 다 이번 범위 밖이다. **지연의 큰 항 둘을 빼고
  작은 항 하나만 움직이면 효과가 턴 간 분산에 묻힌다.** 게다가 "안 쓰게 시킨다"는 확률적이라,
  문구를 지워도 모델이 계속 쓸 수 있다. 결정론적 수단(`text.verbosity`, `max_steps` 하향)이
  전부 범위 밖으로 밀려 있다.
- **근거**: `profiles.yml:20-41`, 이슈가 정한 경계 세 줄.
- **어떻게 피하나**: 이 이슈를 단독으로 병합·측정하지 말고 APP-351 뒤에 붙이거나, 애초에
  "지연을 줄인다"가 아니라 "narration 정책을 명시한다"로 목적을 바꾼다. 후자면 측정 부담이 사라진다.
- **맞았다면 무엇이 관측되나**: 변경 전후 `total_ms` 분포가 겹쳐서 유의한 차이를 못 댄다.

### 7. `text.verbosity` 를 같이 넣으면 어느 쪽이 들었는지 영영 못 가린다

- **갈래**: 호랑이
- **심각도**: 보통
- **무엇이 깨지나**: 프롬프트 변경(확률적, 효과 작음)과 `text.verbosity`(결정론적, 효과 큼)를
  한 PR 에 넣으면 지표가 움직여도 원인을 못 나눈다. 1번 때문에 프롬프트 쪽은 배포 시점마저
  다를 수 있어서 더 섞인다. 비용도 있다. `NodeSpec` 에 필드를 더하는 것은 `profiles.yml`
  스키마 확장이고, `_bedrock()` 경로는 그 필드를 안 받으므로 provider 별로 동작이 갈린다.
  프롬프트 한 줄 고치는 이슈에 붙일 무게가 아니다.
- **근거**: 조사 결과의 `llm/models.py:46`·`application/policies/nodes.py` 항목,
  `caching.py` 는 순서만 정할 뿐 이 필드와 무관하다.
- **어떻게 피하나**: 뺀다. `verbosity` 는 별도 이슈로 돌리고, 이 이슈는 프롬프트만 남긴다.
  둘 다 하고 싶으면 커밋이 아니라 **배포를 두 번** 나눈다.
- **맞았다면 무엇이 관측되나**: 지표가 개선됐는데 "프롬프트 덕인가 verbosity 덕인가"에 답을 못 하고,
  되돌릴 때 둘 다 되돌리게 된다.

### 8. `providers/*` 만 고치고 `chat/*` 을 두는 경계가 근거에서 나오지 않았다

- **갈래**: 호랑이
- **심각도**: 보통
- **무엇이 깨지나**: `chat/meeting`·`chat/workspace` 는 `tools: [notes.read, transcripts.search]`
  로 도구를 **직접** 부른다 (`profiles.yml:58, 76`). 그리고 오케스트레이터 노드는 `answers` 라
  그 프리앰블이 버퍼링도 없이 곧바로 `TextDelta` 로 나간다 (`events.py:80-81`). 인용한
  "routine tool call 을 서술하게 하지 마라"를 곧이곧대로 적용하면 **검색 같은 조회야말로 routine 이고
  `chat/*` 쪽이 더 큰 대상**이다. 거꾸로 `chat/*` 의 문장이 UX 상 필요하다고 판단했다면, 같은 논리가
  승인을 타는 provider 쪽에 더 강하게 걸린다(4번). 어느 쪽이든 지금 경계는 근거와 반대다.
  경계를 "오케스트레이터는 안 건드린다"로 그은 것은 판단이 아니라 안전 반경으로 보인다.
- **근거**: `profiles.yml:54-77`, `events.py:78-83`, `builder.py:34-37`.
- **어떻게 피하나**: 경계를 노드가 아니라 **도구 성격**으로 다시 긋는다. 조회 도구 앞은 줄이고,
  쓰기·승인 도구 앞은 남긴다. 그러면 `chat/*` 과 `providers/*` 에 같은 규칙이 적용되고
  왜 갈랐는지를 설명할 필요가 없어진다.
- **맞았다면 무엇이 관측되나**: 변경 뒤 `note` 프로필(직결 도구 없음) 턴은 안 변하고,
  `workspace` 턴은 여전히 검색 앞 문장을 쓰는데 provider 턴만 조용하다.

### 9. 프롬프트를 고치면 프리필 캐시가 깨진다 — 는 걱정은 안 물린다

- **갈래**: 종이호랑이
- **심각도**: 낮음
- **무엇이 깨지나**: 안 깨진다. `prefill` 은 지시 → 근거 → 이력 순서만 정하고
  (`caching.py:14-18`) provider 의 시스템 프롬프트는 4줄이라 캐시가 걸리는 최소 접두 길이에
  한참 못 미친다. `cache_write_tokens` 가 잠깐 오르더라도 1회성이고, provider 호출의
  프리필 대부분은 시스템 프롬프트가 아니라 `task` 다 (`providers/nodes/model.py:49-52` —
  이력을 안 싣는다). 이 각도로 반대할 이유는 없다.
- **근거**: 위 줄들.
- **어떻게 피하나**: 해당 없음. 이 걱정 때문에 설계를 바꾸지 않는다.
- **맞았다면 무엇이 관측되나**: 변경 직후 `cache_read_tokens` 가 안 떨어진다(= 이 걱정이 헛것이었다).

### 10. 되돌릴 수 있다고 적기 전에, 되돌리는 주체가 git 이 아니다

- **갈래**: 호랑이
- **심각도**: 높음
- **무엇이 깨지나**: 1번의 따름정리다. 새 문구가 실제로 도는 상태는 "Langfuse 에 새 production
  버전이 있는 상태"다. `git revert` 는 fallback 만 되돌리므로 **런타임은 안 돌아온다.**
  되돌리려면 옛 본문으로 `register_prompts.py` 를 다시 돌려 또 하나의 새 버전을 만들거나
  (`_upsert` 가 라벨 이동을 안 한다), Langfuse UI 에서 사람이 라벨을 옮겨야 한다.
  게다가 프롬프트/코드 갈림 감지는 APP-292 로 미뤄져 있어서, **되돌린 뒤에 두 곳이 어긋난 채로
  남아도 아무도 못 본다.** 「되돌리는 조건」에 "PR revert" 라고 쓰면 그건 거짓이다.
- **근거**: `scripts/register_prompts.py:16-26`, `prompts.py:52-64`,
  이슈 경계의 "프롬프트/production 갈림 감지는 APP-292 의 몫".
- **어떻게 피하나**: 「되돌리는 조건」에 **절차**를 적는다 — 되돌릴 커밋 해시, 되돌린 뒤 돌릴 명령,
  Langfuse 에서 확인할 버전 번호. 세 줄이면 된다. 그리고 3번의 `first_token_ms` 악화를
  되돌리는 트리거로 건다.
- **맞았다면 무엇이 관측되나**: 롤백을 시도했는데 Langfuse production 본문이 여전히 새 문구다.

## 안 본 것 <!-- challenger -->

- **Langfuse 에 지금 올라가 있는 `providers/linear`·`providers/github` 의 실제 본문.**
  1번과 10번 전체가 여기에 걸려 있다. yml 과 이미 갈라져 있다면 이 이슈의 전제 자체가 다시 서야 한다.
- OpenAI 프롬프트 가이드 원문과 gpt-5 가 실제로 프리앰블을 억제하는 정도. 6번의 "확률적"이라는
  판단은 이 레포의 코드가 아니라 일반론이라 추측이다.
- APP-319 의 측정 원자료. "86~99%가 첫 토큰 뒤"가 provider 를 태운 턴에서 나온 것인지,
  분석(analysis) 쪽에서 나온 것인지를 못 갈랐다. 3번의 세기가 여기에 달려 있다.
- `handoff` 갈래(`agent/branches/handoff.py`)가 provider 결과를 오케스트레이터로 되돌리는 모양.
  5번의 `TURN_CONTENT` 누적이 승인으로 끊긴 턴에서 어떻게 이어지는지는 안 따라갔다.
