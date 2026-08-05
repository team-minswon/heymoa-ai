# 채팅 추론 강도 최저 칸 복원과 provider effort 하향

`Effort`의 최저 칸을 **지금 쓰는 모델이 실제로 받는 값**으로 맞추고, effort가 붙은
여덟 자리를 한 번씩 다시 정한다. 숫자는 골든셋 eval을 바꾸기 전후로 한 번씩 돌려서 뜬다.

## 이슈 본문과 코드가 어긋난 것

이슈는 APP-350(`c66bbe1`) 병합 전에 쓰였다. 네 가지가 이미 달라져 있어서 **할 일이 줄었고
축이 하나 바뀌었다.**

| 이슈가 말한 것 | 지금 코드 |
|---|---|
| `Effort`가 `low·medium·high` 셋뿐이다 | `MINIMAL`이 이미 있다 (`policies/nodes.py:13`) |
| gpt-5는 `minimal`, gpt-5.6은 `none` | 여덟 자리 **전부** `gpt-5.6-luna`다 (APP-367). gpt-5는 한 자리도 안 남았다 |
| `models.py:27`이 `model_kwargs`로 무조건 내려보낸다 | OpenAI 경로는 `reasoning_effort=` 정식 인자이고 Responses API로 나간다. `model_kwargs`는 bedrock 경로만이고 그 경로를 쓰는 설정은 없다 |
| 프리앰블을 잡는 장치가 없다 | `preamble_first`·`tool_args_keywords`·`tools_finished`·`reasoning_budget` 규칙이 있다 (`tests/evaluation/chatbot/rules.py`) |

**그래서 이 이슈의 진짜 할 일은 "enum에 칸을 더하는 것"이 아니라 최저 칸을 `none`으로
바꾸는 것이다.** `langchain_openai`의 모델 프로필이 `gpt-5.6-luna`의 허용값을
`none·low·medium·high·xhigh·max`로 적고 있어서(`data/_profiles.py`), 지금 enum의
`minimal`은 **우리 모델 어디에도 못 거는 값**이다.

## effort가 어디서 흘러 어디로 나가나

```mermaid
flowchart LR
    Y1["`profiles.yml`<br/>채팅 5자리"] --> P["`NodeSpec.effort`<br/>(`policies/nodes.py`)"]
    Y2["`sections.yml`<br/>분석 3자리"] --> P
    P --> M["`llm/models.py`"]
    M -->|"`reasoning_effort=`"| R["Responses API<br/>`reasoning.effort`"]
    M -.->|"`model_kwargs`. 쓰는 설정 없음"| B[bedrock/litellm]
    R --> N["모델이 안 받는 값이면?<br/>400인지 무시인지 **확인 안 됨**"]
```

굵게 표시한 자리가 1단계에서 답해야 하는 유일한 미지수다. 조용히 무시되면 값을 바꿔놓고도
안 바뀐 채로 굳는다.

## 단계

```mermaid
flowchart LR
    S1["1. 최저 칸 실측<br/>과금 소액"] --> S2["2. enum 교체"]
    S2 --> S3["3. 기준선 eval<br/>과금 1회"]
    S3 --> S4["4. 여덟 자리 재조정"]
    S4 --> S5["5. 확인 eval<br/>과금 1회"]
    S5 --> S6["6. ADR·색인·이슈 댓글"]
    S1 -.->|"`none`이 안 먹으면<br/>2·4를 버리고 6만"| S6
```

### 1. `gpt-5.6-luna`가 최저 칸을 어떻게 받는지 잰다

운영 설정(`LLM_API_KEY`·`LLM_API_BASE`)으로 `models.build`를 거쳐 **한 문장짜리 호출을
세 번** 한다. `effort`만 `none`·`minimal`·`low`로 바꾼다. 스크립트를 새로 만들지 않고
`uv run python -c`로 끝낸다 (일회성이고 남길 것이 없다).

봐야 하는 것은 예외 유무가 아니라 **`usage_metadata`의 `reasoning` 출력 토큰**이다.
값이 `low`와 같으면 프록시가 조용히 삼킨 것이고, 그때는 어떤 칸을 걸어도 아무것도 안 바뀐다.

| 관측 | 뜻 | 다음 |
|---|---|---|
| `none`이 200이고 추론 토큰이 `low`보다 작다 | 최저 칸이 `none`이다 | 2단계로 |
| `none`이 400이다 | 이 배포에서 최저 칸은 `low`다 | 2·4단계를 버리고 그 사실만 ADR에 남긴다 |
| `none`과 `low`의 추론 토큰이 같다 | 값이 안 나가고 있다. 별개의 버그다 | 멈추고 보고. 후속 이슈 |
| `minimal`이 200이다 | 프록시가 값 검증을 안 한다 | 위 판정을 그대로 따르되 ADR에 적는다 |

결과를 `docs/issues/APP-351-effort-floor/findings.md`에 표 한 장으로 남긴다.

### 2. `Effort`의 최저 칸을 `none`으로 바꾼다

`MINIMAL = "minimal"`을 `NONE = "none"`으로 **교체한다**(추가가 아니다). 근거는 셋이다.

- 우리 모델 중 `minimal`을 받는 것이 하나도 없다. 남겨두면 "걸면 터지는 값"이 enum에 산다
- 설정 파일 어디에도 안 쓰인다. 유일한 사용처가 `scripts/measure_chat_latency.py:74`인데
  그 스크립트는 `gpt-5`·`gpt-5-mini` 칸도 같이 들고 있어서 luna 이관 뒤 이미 낡았다
- 되돌리는 값이 한 줄이다. gpt-5로 되돌아가는 날 `MINIMAL`을 다시 적으면 된다

`measure_chat_latency.py`의 `_cells`도 같이 고친다. effort 축은 `none`·`low`,
model 축은 `gpt-5.6-luna`·`gpt-5.6-sol`(또는 축 자체를 뺀다).

### 3. 기준선을 뜬다 (과금 1회)

```bash
uv run pytest -m eval --log-cli-level=INFO 2>&1 | tee docs/issues/APP-351-effort-floor/eval-before.log
```

이 하네스가 기준선 도구인 이유는 `profiles.yml`을 그대로 읽고(`harness.py:252`) 도구·서버는
가짜라 **effort 말고 흔들리는 것이 적어서**다. `scripts/measure_chat_latency.py`는 살아 있는
workspace와 note가 있어야 돌아서 이 브랜치에서 못 돌린다.

로그 한 줄에서 `first_token_ms`(= Langfuse `ttft_seconds`와 같은 양)와 `reasoning_tokens`를
케이스별로 뽑아 중앙값을 적는다. **도구 실행이 가짜라 절대 시간은 운영값이 아니다.**
전후 비교에만 쓴다.

### 4. 여덟 자리를 다시 정한다

**한 번에 두 칸씩 내리지 않는다.** 지금 값에 붙은 주석이 전부 "왜 이 값인가"를 갖고 있어서,
그것을 뒤집는 자리만 근거를 새로 쓴다.

| # | 자리 | 지금 | 제안 | 왜 |
|---|---|---|---|---|
| 1 | `providers.linear` | medium | **low** | 도구 인자 정확도가 medium의 근거였다. `tool_args_keywords`가 그 근거를 판정하므로 한 칸만 내려 확인한다 |
| 2 | `providers.github` | medium | **low** | linear과 갈라놓으면 어느 provider가 느린지 비교가 안 된다 (기존 주석의 규칙을 지킨다) |
| 3 | `profiles.note.orchestrator` | low | **none** | 근거가 컨텍스트에 통째로 들어와 있는 즉답이다. 고를 것이 없어서 추론이 할 일이 없다 |
| 4 | `profiles.meeting.orchestrator` | low | low 유지 | 검색을 돌릴지 provider로 넘길지를 고른다. 잘못 고르면 왕복이 붙어서 내린 이득을 도로 문다 |
| 5 | `profiles.workspace.orchestrator` | low | low 유지 | 목록만 보고 정하는 자리라 판단이 곧 품질이다 (기존 주석) |
| 6 | `sections.overview` | low | **none** | 전사를 그대로 줄인다. 주석이 이미 "셋 중 가장 싸도 되는 자리"라고 적고 있다 |
| 7 | `sections.action_items` | low | low 유지 | 담당자·할 일 짝을 뽑는다. eval의 `owner_task_pairs`가 이 자리에 걸린다 |
| 8 | `sections.insights` | low | low 유지 | 셋 중 판단이 가장 깊고, 이미 실행 항목 혼입으로 한 번 걸린 자리다 |

바꾸는 것은 넷(1·2·3·6)이고 넷은 근거를 확인만 한다. **여덟 자리 모두 주석 한 줄로 왜
그 값인지 남는다** — 안 바꾼 자리도 위 표의 문장이 yml 주석과 같은 말인지 확인한다.

`providers.*`의 `max_steps: 6`은 안 건드린다. 도구 왕복은 APP-365의 축이고, 여기서 같이
흔들면 어느 쪽이 숫자를 움직였는지 못 가른다.

### 5. 같은 조건으로 다시 잰다 (과금 1회)

```bash
uv run pytest -m eval --log-cli-level=INFO 2>&1 | tee docs/issues/APP-351-effort-floor/eval-after.log
```

전후 표를 `findings.md`에 적는다. 열은 `first_token_ms` 중앙값 · `reasoning_tokens`
중앙값 · 실패한 규칙 이름이다.

**되돌리는 신호는 시간이 아니라 규칙이다.** `preamble_first`·`tool_args_keywords`·
`tools_finished`·`all_mentioned` 중 하나라도 전보다 떨어지면 그 자리를 원래 값으로 되돌리고,
되돌린 사실을 표에 남긴다.

덤으로 `provider-*.json` 두 케이스의 `reasoning_ceiling: 4000`은 "실측 전 잠정값"이라고
`why`에 적혀 있다. 이번에 실측이 생기므로 **after 값의 1.5배로 좁힌다.** 이것이 다음 사람이
effort를 몰래 올릴 때 걸리는 그물이 된다.

### 6. 남기는 것

- `docs/decisions/2026-08-06-chat-effort-floor.md` — APP-319 findings가 "기본값 변경은
  ADR 한 장과 함께 후속 이슈에서 간다"고 예약해 둔 자리다. `scope: service`,
  `status: active`, 되돌리는 조건은 5단계의 규칙 넷
- `docs/README.md`의 결정 표에 한 줄 (`test_docs_index.py`가 대조한다)
- Linear 댓글 ②(설계 확정)와 ⑤(완료). ⑤에 전후 `ttft_seconds` 숫자를 적는다

## 검토했지만 안 고른 것

| 안 | 왜 안 골랐나 |
|---|---|
| `NONE`을 **더하고** `MINIMAL`을 남긴다 | 지금 모델 중 `minimal`을 받는 것이 없다. 걸면 터지거나 무시되는 값을 enum에 두면 다음 사람이 그걸 고른다. 되돌아갈 때 한 줄이라 비용이 낮다 |
| 모델별 최저 칸을 `models.py`가 자동으로 고른다 | 모델이 사실상 하나(luna)인데 매핑 표를 하나 새로 만든다. 자리마다 왜 그 값인지를 사람이 못 읽게 된다. 모델이 둘 이상 갈릴 때 다시 본다 |
| 여덟 자리를 전부 최저 칸으로 내리고 깨지는 데를 되돌린다 | 한 회차에 여덟을 흔들면 어느 자리가 규칙을 깨뜨렸는지 못 가른다. eval이 과금이라 되돌리기 회차가 그대로 돈이다 |
| `measure_chat_latency.py`로 기준선을 뜬다 | 살아 있는 workspace·note와 heymoa-server가 필요하다. APP-319도 같은 이유로 못 돌렸다 |
| eval을 회차마다 3번 돌려 분산을 잡는다 | 6회차 과금이다. 대신 흔들림이 적은 `reasoning_tokens`를 같이 본다 (아래 구멍 참고) |
| APP-350의 반응성 회귀 게이트를 기다린다 | 이미 병합됐다(`c66bbe1`). 기다릴 것이 없다 |

## 테스트

정상 경로보다 **잘못된 값이 어떻게 실패하는지**가 중요하다. 조용히 기본값으로 떨어지면
설정을 고쳐도 안 바뀐 채 굳는다.

| 무엇 | 어떻게 실패해야 하나 |
|---|---|
| `Effort`에 `none`이 있다 | `Effort("none")`이 살아야 한다 |
| yml에 없는 강도를 적었다 (`effort: minimal`) | `load_chat_policy`가 `ValidationError`로 **기동을 막아야** 한다. 기본값 medium으로 조용히 떨어지면 안 된다 |
| `effort` 키를 빼먹었다 | 기본값 `medium`이 들어간다. 최저 칸이 아니라 medium인 것이 안전한 쪽이므로 이 동작을 그대로 고정한다 |
| `models.build`가 OpenAI 경로에 강도를 넘긴다 | `reasoning_effort == "none"`이 실제로 실린다. `tests/unit/infrastructure/llm/test_models.py`에 한 줄 |
| bedrock 경로 | `model_kwargs["reasoning_effort"]`로 간다. 지금 쓰는 설정은 없지만 경로가 남아 있으니 기존 테스트를 유지한다 |
| 여덟 자리가 실재하는 강도 값인가 | `profiles.yml`·`sections.yml`을 로드해서 effort가 전부 `Effort` 멤버인지. 로더가 이미 판정하므로 새 테스트는 안 만든다 |

프리앰블·도구 인자·근거 인용은 단위 테스트가 못 잡는다. 그건 `-m eval`의 규칙 넷이고
3·5단계가 그 자리다.

## 성공 기준

```bash
uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter
uv run pytest -m "not eval and not integration and not e2e"

# 최저 칸이 실재하고 minimal은 사라졌다
uv run python -c "from heymoa.application.policies.nodes import Effort; print([e.value for e in Effort])"

# 여덟 자리 전부에 값과 이유가 있다 (사람이 읽는다)
grep -n -B3 'effort:' src/heymoa/infrastructure/config/profiles.yml src/heymoa/infrastructure/config/sections.yml

# 색인이 ADR과 맞는다
uv run pytest tests/unit/rules/test_docs_index.py
```

- `findings.md`에 1단계 실측 표와 3·5단계 전후 표가 있다
- `first_token_ms` 중앙값이 기준선보다 **내려갔고**, eval 규칙 넷이 하나도 안 떨어졌다.
  두 숫자가 Linear ⑤ 댓글에 있다
- ADR 한 장과 `docs/README.md` 한 줄이 있다

## 내가 찾은 구멍

- **표본이 얇다.** 케이스 10개를 전후 한 번씩 돌린다. `first_token_ms`는 회선과 캐시로
  흔들려서, 중앙값이 조금 내려간 것으로는 "내려갔다"고 말 못 한다. 그래서 흔들림이 적은
  `reasoning_tokens`를 같이 적고, **둘이 같은 방향일 때만** 효과로 읽는다. 반대 방향이면
  "판정 못 함"으로 적는다. 회차를 늘리는 것이 정답이지만 과금이 회차에 비례한다
- **eval의 TTFT는 운영 TTFT가 아니다.** 도구와 서버가 가짜라 도구 지연이 0에 가깝다.
  전후 비교로만 쓴다고 `findings.md`에 못박는다
- **캐시가 순서 효과를 만든다.** before를 먼저 돌리므로 after가 프롬프트 캐시 덕을 볼 수
  있다. APP-319는 축을 섞어서 이걸 피했는데 여기서는 못 섞는다(코드가 바뀐다).
  after가 좋게 나오는 쪽으로 치우친 비교라는 것을 표에 적는다
- **3번 자리(`note`)가 가장 위험하다.** 가장 흔한 턴이라 여기가 나빠지면 체감이 가장
  크다. 그런데 `note` profile은 검색 도구가 없어서 `preamble_first`가 `None`(해당 없음)이
  된다. 즉 **이 자리는 프리앰블 규칙이 안 지킨다.** 걸리는 것은 `all_mentioned`뿐이다
- **`sections.overview`는 다른 eval이 본다.** `tests/evaluation/analysis/`가 걸리므로
  전후 비교에 분석 쪽 실패도 같이 읽어야 한다. 3·5단계가 `-m eval` 전체라 같이 돈다

## 못 찾은 것 / 확인 못 한 것

- **`gpt-5.6-luna`에 `none`을 걸면 실제로 어떻게 되는지.** 라이브러리 프로필이 허용값을
  적고 있을 뿐이고, 우리가 붙는 `LLM_API_BASE`가 그대로 전달하는지는 **호출해 봐야 안다.**
  그것이 1단계인 이유다. 추측을 사실처럼 적지 않는다
- **`none`이 도구 호출 자체를 약하게 만드는지.** provider를 medium→low로만 내리고 none을
  안 건 이유가 이 미지수인데, 근거는 "확인 못 했으니 한 칸만"이지 측정이 아니다
- **`reasoning_tokens`가 정말 안 흔들리는지.** APP-333 주석이 그렇게 적고 있어서 그대로
  받았다. 우리가 잰 분산은 없다
- **프록시가 값 검증을 하는지.** `minimal`이 200으로 통과하면 검증이 없다는 뜻인데,
  그때 `none`이 정말 반영됐는지는 추론 토큰 말고 확인할 방법을 못 찾았다
