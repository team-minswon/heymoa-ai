# provider 프롬프트의 도구 알림 감축과 출력 길이 제어 — 구현 계획

## 순서 <!-- designer -->

```mermaid
flowchart LR
    T1["1 `output_tokens` 계기"] --> T2["2 프롬프트 문구"] --> T3["3 본문 단언"] --> T4["4 침묵 턴 경계"] --> T5["5 Langfuse 등록"]
    T0["0 production 본문 확인"] --> T2
```

계기(1)를 먼저 넣는다. 프롬프트를 먼저 바꾸면 바꾸기 전 기준선을 못 잡는다.
0은 명령 하나짜리 확인이라 태스크로 안 세고 1과 같이 한다 — Langfuse production이 이미 yml과
갈라져 있으면 2의 기준선이 달라진다.
2와 3은 같은 파일 짝이라 붙어 있다. 4는 2가 만드는 조건(서술 없는 provider 턴)을 검증하므로 2 뒤다.
5는 코드가 아니라 배포 행위라 맨 끝이고, 되돌리는 절차가 spec에 있다.

## 태스크 <!-- designer -->

### 1. `output_tokens` 계기

- **고칠 것**: `src/heymoa/infrastructure/observability/metrics.py`, `tests/unit/infrastructure/observability/test_metrics.py`
- **무엇을**: `TurnMetrics`에 `output_tokens: int = 0` 필드를 더한다.
  `record_usage`(122~136줄)에 `self.output_tokens += _count(usage.get("output_tokens"))` 한 줄.
  `_emit`(170~191줄) 포맷 문자열에 `output_tokens=%d`와 인자를, `_scores`(237~249줄)에
  `("output_tokens", float(self.output_tokens))`를 더한다. `reasoning_tokens`는 그대로 두고
  겹쳐 세지 않는다 (Responses usage에서 `output_tokens`가 reasoning을 포함한다는 전제를 안 세운다 —
  두 값을 따로 남기고 해석은 관측 쪽에서 한다).
  같이: `.env`에 Langfuse 키가 있으면 `uv run python -m scripts.register_prompts`를 **읽기만** 하려고
  돌리지 말고, Langfuse UI나 `client.get_prompt(name, label="production")` 한 줄로 현재 production
  본문을 확인해 기준선을 이슈 댓글에 남긴다. 키가 없으면 "확인 못 함"을 남긴다.
- **덮는 케이스**: spec 「테스트 케이스」의 4, 5, 6, 7, 9
- **검증**: `uv run pytest tests/unit/infrastructure/observability/test_metrics.py -m "not eval"` 을 돌려서
  다섯 케이스가 통과하면 됩니다. 로그 필드는 `caplog`로 `output_tokens=`가 한 줄에 있는지 단언합니다

### 2. provider 프롬프트 문구

- **고칠 것**: `src/heymoa/infrastructure/config/prompts.yml`
- **무엇을**: `providers/linear`(36줄)와 `providers/github`(42줄)의 둘째 줄을 spec 「설계」의 세 줄로
  바꾼다. 첫 줄("맡은 … 작업만 수행합니다. 한국어 존댓말로 답합니다.")과 셋째·넷째 줄은 글자 그대로 둔다.
  두 프롬프트의 새 규칙 줄은 **서로 같은 글자**여야 한다. `chat/*`·`analysis/*`는 안 건드린다.
- **덮는 케이스**: spec 「테스트 케이스」의 1, 2, 3
- **검증**: `git diff --stat -- src/heymoa/infrastructure/config/prompts.yml` 이
  이 파일 하나만 보이고, `uv run pytest tests/unit/infrastructure/config/test_policies.py -m "not eval"` 이
  통과하면 됩니다 (이름 대조 기존 테스트가 안 깨졌다는 뜻입니다)

### 3. 프롬프트 본문 단언

- **고칠 것**: `tests/unit/infrastructure/config/test_policies.py`
- **무엇을**: `load_prompts()`의 `providers/linear`·`providers/github` 본문을 보는 단언을 더한다.
  옛 문구 `"도구를 부르기 전에 무엇을 할지"`가 **없어야** 하고 `"첫 도구"`가 **있어야** 한다.
  그리고 두 본문의 첫 줄을 뺀 나머지 줄 집합이 같아야 한다.
  단언 하나에 테스트 하나를 둔다(레포 규칙). docstring에 "왜 본문을 지키나"를 한 줄 — 이 변경을
  잡는 자동 검사가 이것뿐이고, eval에는 provider handoff 케이스가 없다.
- **덮는 케이스**: spec 「테스트 케이스」의 1, 2, 3, 10
- **검증**: `uv run pytest tests/unit/infrastructure/config/test_policies.py -m "not eval"` 이 통과하고,
  `prompts.yml`의 새 규칙 줄을 손으로 지우면 그 테스트가 **빨개지는 것**을 한 번 확인하면 됩니다 (케이스 10)

### 4. 서술 없는 provider 턴의 경계

- **고칠 것**: `tests/unit/infrastructure/agent/chatbot/test_stream_events.py`
  (필요하면 `tests/unit/infrastructure/agent/chatbot/test_provider_model_node.py`)
- **무엇을**: provider 모델 노드가 텍스트 없이 `tool_calls`만 내는 턴을 만든다. `TURN_CONTENT`가
  안 쌓이는 것을 단언하고, 오케스트레이터도 텍스트를 못 낸 조합에서 `NO_ANSWER`가 나는지 본다
  (`session.py:119~123`). **소스는 안 고친다** — 지금 동작이 옳은지를 못 박는 테스트다.
  여기서 `_narrated` 버퍼가 `pop` 안 되는 것을 보게 되면 고치지 말고 `creating-issues`로 후속 이슈를 판다
  (spec 「걸쳐 있는 것」의 마지막 줄).
- **덮는 케이스**: spec 「테스트 케이스」의 8
- **검증**: `uv run pytest tests/unit/infrastructure/agent/chatbot -m "not eval"` 이 통과하면 됩니다

### 5. Langfuse production 등록

- **고칠 것**: 코드 없음. `scripts/register_prompts.py`를 실행한다
- **무엇을**: 1~4가 병합된 뒤 `uv run python -m scripts.register_prompts`를 돌린다.
  출력의 `providers/linear`·`providers/github` 두 줄을 이슈 댓글에 그대로 붙인다.
  키가 없는 환경이면 스크립트가 exit 0으로 조용히 끝나므로, "Langfuse 키가 없습니다"가 찍혔으면
  등록이 **안 된 것**이라고 댓글에 명시한다.
- **덮는 케이스**: spec 「테스트 케이스」 해당 없음. 배포 행위라 단위로 안 잡힌다
- **검증**: `uv run python -m scripts.register_prompts` 를 **두 번** 돌려서, 첫 번째에 두 줄이
  `created`(또는 이미 같으면 `skipped`)로 나오고 두 번째에 두 줄 모두 `skipped`로 나오면 됩니다.
  두 번째에도 `created`가 나오면 멱등이 깨진 것이니 멈추고 보고합니다

## 반박에 대한 답 <!-- designer -->

| 반박 | 어떻게 했나 |
|---|---|
| 1. `prompts.yml`을 고쳐도 런타임은 안 바뀐다. 원본은 Langfuse production이다 | **맞다. 고쳤다.** 태스크 5를 산출물로 세우고, spec 「되돌리는 조건」에 세 줄짜리 절차(revert → register 재실행 → 버전 본문 눈확인)를 적었다. 「지금 어떻게 생겼나」에도 `_resolve`가 production을 먼저 읽는다는 사실을 명시했다 |
| 2. 줄이겠다는 "출력 토큰"을 재는 계기가 없다 | **맞다. 고쳤다.** 태스크 1이 `output_tokens`를 `record_usage`·`_emit`·`_scores` 세 자리에 넣는다. 이슈에 없던 일을 범위에 더한 것이고, 이게 없으면 성공 기준에 붙일 판정 명령이 안 나온다 |
| 3. 프리앰블을 없애면 `first_token_ms`가 오히려 나빠진다 | **맞다. 설계를 바꿨다.** 첫 도구 호출 앞 한 문장을 **남긴다**. 그것이 그 턴의 첫 출력인 경우가 있고 `mark_output()`이 거기 걸려 있다. 더해서 `first_token_ms` 중앙값 상승을 spec 「되돌리는 조건」 첫 줄로 걸었다 |
| 4. `narrates`는 `providers.MODEL` 하나뿐이라 줄인 만큼이 침묵 구간이 된다 | **맞다. 설계를 바꿨다.** 반박이 제안한 대로 "국면"을 모델 재량이 아니라 **승인이 걸리는 쓰기 도구 앞**으로 못 박았다. 조회 반복만 줄인다. 승인 카드 앞 `TextDelta` 부재를 되돌리는 조건에 넣었다 |
| 5. 그 문장은 화면 장식이 아니라 저장되는 답의 일부다 | **맞다. 반영했다.** spec 「걸쳐 있는 것」에 "저장되는 대화 기록" 줄을 넣었고, `TURN_CONTENT`가 비어 `NO_ANSWER`가 나는 경계를 테스트 케이스 8과 태스크 4로 세웠다 |
| 6. 큰 항(추론 강도·`max_steps`)을 다 범위 밖으로 빼고 작은 항만 건드린다 | **부분적으로 맞다. 목적을 다시 썼다.** 절감 폭을 성공 기준에서 뺐다(판정 불가로 명시). 이 이슈가 확실히 남기는 것은 ① 서술 정책을 도구 성격으로 명시한 것과 ② 출력 토큰을 잴 수 있게 된 것이다. APP-351 뒤로 미루자는 제안은 **안 받는다** — 계기(태스크 1)가 먼저 들어가야 APP-351도 잴 수 있다 |
| 7. `text.verbosity`를 같이 넣으면 어느 쪽이 들었는지 못 가린다 | **맞다. 뺐다.** 이슈 「할 일」 셋째 줄("볼지 봅니다")에 대한 답을 spec 「하지 않는 것」에 **안 넣는다**로 명시했다. 「검토한 다른 안」에도 한 줄로 남겼다. 필요해지면 별도 이슈다 |
| 8. `providers/*`만 고치고 `chat/*`을 두는 경계가 근거에서 안 나왔다 | **절반은 틀렸다.** `chat/*`은 "**handoff** 전에 한 문장"이라 호출당 서술 지시가 아니다. 이 이슈가 지우려는 대상이 거기엔 애초에 없다. 오케스트레이터는 `answers`라 그 텍스트가 곧 답이고, 줄이면 답이 짧아진다. 다만 "경계를 도구 성격으로 그으라"는 제안은 **옳고, providers 안에서 그대로 채택했다**(반박 4와 같은 수정). 근거를 spec 「검토한 다른 안」 넷째 줄에 적었다 |
| 9. 프롬프트를 고치면 프리필 캐시가 깨진다는 걱정은 안 물린다 | **맞다(종이호랑이). 걱정을 버렸다.** 확인까지 했다 — provider 프리필에 이력이 안 실리고 대부분이 도구 스키마이며, `github`은 프리필이 1024 미만이라 프롬프트 캐시가 원래 안 걸린다. 이슈 본문의 "공통 앞부분을 깨지 않는다"는 제약을 설계 제약이 아니라 **사실 기록**으로 spec 「걸쳐 있는 것」 마지막 줄에 남겼다 |
| 10. 되돌리는 주체가 git이 아니다 | **맞다. 고쳤다.** 「되돌리는 조건」에 "PR revert"라고 안 쓰고 3단계 절차를 적었다. `_upsert`가 라벨을 안 옮기고 새 버전만 만든다는 것도 같이 적었다. APP-292가 없어서 갈림을 자동으로는 못 본다는 사실은 그대로 남는다 |
| (challenger가 안 본 것) Langfuse production의 실제 본문 | **태스크 1에 확인 절차를 붙였다.** 키가 없으면 확인 못 한 채로 진행하고 그 사실을 이슈 댓글에 남긴다. spec 「확인 못 한 것」 첫 줄이 이것이다 |
