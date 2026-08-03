# APP-353 캐시·비용 검토

Responses API 전환에서 프롬프트 캐시와 과금만 본다. 설계 전체는 `spec.md`가 갖는다.

출처는 전부 OpenAI 문서다.

- 프롬프트 캐시: https://developers.openai.com/api/docs/guides/prompt-caching
- 배포 체크리스트(`prompt_cache_key`): https://developers.openai.com/api/docs/guides/deployment-checklist

## 1. 도구 스키마는 캐시 프리픽스에 들어간다. linear는 이미 1,024를 넘는다

문서가 두 곳에서 말한다.

> "Content that can be cached includes ... the messages array and list of available tools for tool use"
> — Requirements > What can be cached

> "This principle also applies to images and tools, which must be identical across requests."
> — Structuring prompts

자동 캐시 조건은 "프롬프트가 1,024 토큰 이상"이고, 그 프롬프트에 도구 목록이 포함된다.
`bind_tools`로 넘기는 우리 스키마를 `convert_to_openai_tool` → compact JSON → `o200k_base`로 셌다.

| 묶음 | 도구 | 스키마 토큰 | + 시스템 프롬프트 | 1,024 |
|---|---|---|---|---|
| `linear.issues` | 5 (`list_teams` 92 · `list_team_options` 233 · `search_issues` 257 · `create_issue` 314 · `update_issue` 547) | **1,443** | 77 → **1,520** | 넘는다 |
| `github.issues` | 3 (`list_repos` 100 · `search_issues` 101 · `create_issue` 114) | **315** | 78 → **393** | 못 넘는다 |
| `notes.read` | 1 | 121 | — | — |
| `transcripts.search` | 1 | 119 | — | — |
| `handoff_linear` / `handoff_github` | 1 / 1 | 89 / 90 | — | — |

**그래서 "`max_steps: 6` 왕복이 전부 콜드"는 linear에서는 사실이 아니다.** 첫 호출부터
1,520 토큰 프리픽스가 캐시 대상이고, 2회차부터 시스템 프롬프트 + 도구 스키마 전부가 적중한다.
프롬프트를 늘릴 이유가 없다.

숫자를 못 대는 것: 실제 과금 토큰은 compact JSON이 아니라 OpenAI 내부 렌더 형태로 센다.
문서가 그 형태를 공개하지 않아 오차를 못 댄다. linear는 1,024 대비 48% 여유라 렌더 차이로
뒤집히지 않고, github는 1,024의 38%라 역시 뒤집히지 않는다. 경계에 걸린 자리는 없다.

또 하나. 캐시 판정은 **프롬프트 전체** 길이로 하지 우리 정적 프리픽스만 보지 않는다.
github도 도구 결과가 쌓이면 2~3회차에서 1,024를 넘겨 그 시점부터 캐시가 걸릴 수 있다.
회차별 실제 프롬프트 크기는 안 재고 있어서 **몇 회차부터 넘는지는 못 댄다.** 재려면
`TurnMetrics.prefill_tokens`를 호출 단위로 나눠 남겨야 한다(지금은 턴 누적).

오케스트레이터 쪽 정적 프리픽스는 셋 다 1,024 아래다. 노트 근거가 붙어야 넘는다.

| 프로파일 | 프롬프트 + 직결 도구 + 핸드오프 | 합 |
|---|---|---|
| `chat/meeting` | 89 + 121 + 119 + 89 + 90 | 508 |
| `chat/note` | 88 + 89 + 90 | 267 |
| `chat/workspace` | 82 + 121 + 119 + 89 + 90 | 501 |

## 2. github 프롬프트는 1,024까지 채우지 않는다

지금 393이라 **631 토큰을 더 넣어야** 캐시가 걸린다. 그 631은 적중해도 매 호출 읽기 요금이
붙고, 첫 호출에는 1.25배 쓰기 요금이 붙는다. 손익분기를 핸드오프당 모델 호출 수 `k`로 풀면

```
현행    393k
패딩    1.25 × 1030 + 0.1 × 1030 × (k-1) = 1184.5 + 103k
같아지는 지점  k ≈ 4.1
```

github 핸드오프가 평균 4회 넘게 모델을 부르지 않으면 패딩은 손해다. **평균 회차는 못 댄다.**
Langfuse에 `tool_roundtrips` score가 이미 쌓이고 있으니 거기서 읽으면 된다. 그 분포를 보기
전에 프롬프트를 늘리는 것은 근거 없는 지출이다.

늘린다면 패딩이 아니라 왕복을 줄이는 것만 넣는다. 둘이다.

1. **저장소 해석 규칙.** task에 저장소 이름이 있으면 `github_list_repos`를 부르지 말고
   `owner/name`을 바로 만든다. 모호할 때만 목록을 부른다. 왕복 하나가 통째로 사라진다.
2. **검색 질의 템플릿과 종료 조건.** `repo:owner/name is:issue in:title <키워드>` 형태를 예시로
   박고, "결과가 0이면 다시 검색하지 말고 바로 생성한다"를 명시한다. 지금 프롬프트의
   "저장소와 이슈를 조회한 뒤"는 몇 번 조회하는지를 안 정해서 재검색 루프가 열려 있다.

`github.py`의 `SEARCH_FIRST` 가드가 검색을 강제하지만, 무엇으로 검색할지는 안 정한다.
왕복이 새는 자리가 거기다.

## 3. `prompt_cache_key`를 `spec.prompt` 그대로 쓰면 analysis에서 어긋난다

> "Requests are routed to a machine based on a hash of the initial prompt prefix, typically the
> first 256 tokens. Providing a `prompt_cache_key` parameter combines with this hash to influence
> routing" — How it works > Cache Routing

키는 **프리픽스가 같은 요청을 같은 기계로 모으는** 값이다. 프리픽스가 같은데 키가 다르면
갈라지고, 프리픽스가 다른데 키가 같으면 한 기계에 남의 캐시가 쌓인다. 여덟 이름을 그 기준으로 본다.

| 이름 | 프리픽스가 같은 단위 | `spec.prompt` 키가 맞나 |
|---|---|---|
| `providers/linear` · `providers/github` | 프롬프트 + 도구 스키마. 사용자·노트와 무관하게 동일 | 맞다 |
| `analysis/overview` · `action_items` · `insights` | **셋의 시스템 프롬프트가 바이트 단위로 같고** 전사도 같다. 프리픽스가 셋 다 동일 | **틀리다. 셋을 갈라 놓는다** |
| `chat/meeting` · `note` · `workspace` | 노트별·연동 조합별로 갈린다. 공통은 267~508 토큰뿐이라 그 자체로는 캐시가 안 걸린다 | 너무 굵다 |
| `chat/rejection` | 호출 자리 확인 안 함 | 못 댄다 |

**analysis가 가장 나쁘다.** `section.py:60`의 주석이 "섹션마다 다른 것은 맨 뒤"라고 캐시를
노리고 순서를 잡아 놨는데, 키를 섹션 이름으로 주면 같은 전사를 쓰는 세 호출이 서로 다른
기계로 라우팅된다. 설계 의도를 키가 되돌린다. 셋은 한 키(`analysis` 또는 `run_key`)로 묶어야 한다.

`chat/*`는 반대 방향이다. 프리픽스가 노트마다 갈리는데 키가 하나라 워크스페이스 전체 트래픽이
한 기계로 몰린다. 라우팅만 영향받고 정확성은 안 깨지지만, 서로를 밀어내서 적중률이 떨어진다.
`f"{spec.prompt}:{note_id}"`처럼 대화 단위를 키에 넣는 편이 맞다.
연동 조합이 도구 목록을 바꾸는 것(`orchestrator/binding.py`)도 같은 이유로 키에 섞을 후보다.
다만 **키를 잘게 쪼갤수록 기계당 트래픽이 줄어 캐시 수명 안에 재방문할 확률도 준다.**
캐시 유효 시간을 문서에서 확인 안 했으므로 어느 쪽이 이길지는 **못 댄다.**

## 4. 손익분기 적중률: 캐시 읽기가 0.1배일 때 21.7%

> "Cache writes have no additional fee on models before the GPT-5.6 family. For GPT-5.6 models and
> later, cache writes cost 1.25× the uncached input token rate" — Prompt caching

uncached 입력 단가를 1, 캐시 읽기 배수를 `r`, 프리픽스 `N` 토큰, 적중률 `h`로 둔다.

```
캐시 없음(1,024 미만)   N
캐시 있음               h × rN + (1-h) × 1.25N
같아지는 지점           h(1.25 - r) = 0.25   →   h* = 0.25 / (1.25 - r)
```

| 가정 `r` | 손익분기 `h*` |
|---|---|
| 0.1 (gpt-5 계열 캐시 입력 = 입력의 1/10) | **21.7%** |
| 0.25 (gpt-4o 계열 비율) | 25.0% |

가정: 미스마다 쓰기가 한 번 일어난다, 프리픽스 길이가 호출마다 같다, 출력·추론 토큰은 무관하다.
**gpt-5.6의 캐시 입력 단가는 문서에서 확인 못 했다.** 쓰기 1.25배만 확인했다. 그래서 표를 `r`로
두고 두 값을 놨다. `r`이 무엇이든 손익분기는 20~25% 사이다.

우리 트래픽 모양에 대입한다.

| 자리 | 호출당 적중 모양 | 21.7% 넘나 |
|---|---|---|
| provider linear 루프 | 1회 미스 + 최대 5회 적중 → 최대 83% | 넘는다 |
| provider github 루프 | 프리픽스가 1,024 미만이라 캐시 자체가 없음 | 해당 없음 |
| 오케스트레이터, 같은 노트 안 여러 턴 | 근거가 동일해 2턴째부터 적중 | 넘을 가능성이 크다 |
| **분석 섹션 셋** | **동시 실행이라 셋 다 미스. 적중 0%** | **못 넘는다** |

마지막 줄이 이번 전환에서 새로 생기는 손해다. 섹션 셋은 같은 전사를 동시에 던지므로
서로의 캐시를 못 본다. gpt-5까지는 쓰기가 공짜라 손해가 없었는데, gpt-5.6부터 전사 `T`에 대해

```
지금(gpt-5)     3T
그대로 gpt-5.6  3 × 1.25T = 3.75T      (+25%, 적중 0)
직렬로 어긋내면 1.25T + 2 × 0.1T = 1.45T  (-52%, 총 소요 시간은 늘어남)
```

```mermaid
flowchart LR
    subgraph 지금["동시 실행 — 셋 다 쓰기"]
        A1[개요 1.25T] & A2[액션 1.25T] & A3[인사이트 1.25T]
    end
    subgraph 어긋내면["첫 섹션 뒤에 나머지"]
        B1[개요 1.25T] --> B2[액션 0.1T] & B3[인사이트 0.1T]
    end
```

전사가 몇 토큰인지 안 재고 있어서 **금액은 못 댄다.** 다만 전사는 이 시스템에서 가장 큰
입력이고 섹션 셋이 통째로 다시 보내므로, 여기가 유일하게 자릿수가 다른 자리다.
`TiktokenMeasure`가 이미 있으니 분석 진입에서 전사 토큰 한 번 재서 로그에 남기면
다음 판단은 숫자로 한다. 직렬화는 첫 산출물 시각(`mark_output`)을 안 늦추지만 전체 분석
시간을 늘리므로, 전사 크기를 재기 전에는 결정하지 않는다.

`prompt_cache_options.mode: "explicit"`으로 쓰기 대상을 좁히는 길도 문서에 있다.
전사를 쓰기 대상에서 빼면 3.75T가 3T로 돌아간다. 적중을 포기하고 회귀만 막는 선택이다.

## 5. 관측: 지금 지표로는 요금을 못 센다

`metrics.py:129`가 `cache_read`만 더한다. 쓰기가 공짜였을 때는 그것으로 충분했지만,
1.25배가 붙는 순간 `cache_hit_ratio` 하나로는 비용이 올랐는지 내렸는지 못 판정한다.
같은 적중률에서도 쓰기 토큰 수에 따라 요금이 갈린다.

`langchain-openai`가 OpenAI의 `cache_write_tokens`를 `input_token_details["cache_creation"]`으로
이미 넣어준다(`langchain_openai/chat_models/base.py:4151`). 한 줄이면 잡힌다.

```
cache_write_tokens = input_token_details["cache_creation"]
요금(입력) = (input - read - write) × 1 + read × r + write × 1.25
```

score로는 `cache_hit_ratio` 옆에 `cache_write_ratio`를 같이 남긴다. 하나만 보면
"적중률이 올랐는데 요금도 올랐다"를 설명할 수 없다.

## 안 본 것

- eval 스위트(`tests/eval`). 이번 변경이 프롬프트 **내용**을 안 건드리면 재실행이 필요 없다.
  2절의 github 프롬프트를 늘리기로 하면 그때 한 번 돈다(과금되므로 한 번만)
- Responses API와 Chat Completions의 캐시 동작 차이. 문서에서 확인 안 했다
- `chat/rejection`이 어디서 불리는지, 캐시 대상인지
