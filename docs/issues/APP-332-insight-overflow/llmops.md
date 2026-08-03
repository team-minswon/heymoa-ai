# LLMOps 검토 (APP-332)

## 1. 상한값

**실측 분포는 없습니다.** `docs/llmops/eval.md`·`golden-dataset-brief.md` 어디에도 노트 요약
길이나 턴당 입력 토큰 분포가 없다. Langfuse에는 데이터가 있다 —
`observability/metrics.py:106` 이 `prefill_tokens`·`cache_read_tokens` 를 기록하고
`cache_hit_ratio` 를 score로 올린다. 다만 레포에 뽑아둔 숫자가 없어서 설계 시점에 못 쓴다.

대신 **이미 있는 예산으로 정한다.** 세 필드 각각 **2,000자**.

| 근거 | 값 |
|---|---|
| 실측 인사이트 최대 | 1,616자 → 2,000이면 오늘 실제 노트는 하나도 안 잘린다. 회귀 없이 상한만 생긴다 |
| 도구 경로 상한 (`tools/notes.py:14`) | 8,000자. 세 필드 최악 6,000 ≤ 8,000 이라 요약이 전사를 통째로 밀어내는 일이 원천 차단된다 |
| 이력 예산 (`config/profiles.yml:14`) | 24,000자. 요약 블록이 그 1/4을 넘지 않는다 |

글자→토큰: 한국어 markdown은 o200k_base에서 대략 **1글자 ≈ 0.9~1.3 토큰**이다.
6,000자면 최악 6~8k 토큰이 매 턴 SystemMessage로 실린다. 지금 실측(~2.5k자, ~3k 토큰)에서
늘어나는 것이 아니라 **꼬리를 자르는 것**이므로 평균 비용은 그대로다.

배포 뒤 Langfuse의 `prefill_tokens` p95를 한 번 보고 조인다. 그때가 실측으로 정하는 시점이다.

## 2. 생성 쪽 상한 (APP-328 이후)

**없습니다.** `config/sections.yml:39-50` 의 `insights` instruction에 개수도 길이도 없다.
"없으면 아무것도 쓰지 마라"만 있고 상한이 없어서 18개가 나온 것이다.
스키마도 못 막는다 — `application/dto/notes.py:25`·`server/schemas/callback.py:16` 둘 다
그냥 `str` 이다.

**이번 이슈에서 생성 쪽은 건드리지 않는다.** 지시문을 고치면 eval을 돌려야 하고(과금),
이미 저장된 노트는 그대로라 렌더 상한이 어차피 필요하다. 렌더 상한 하나가 두 경로
(`retrievers/whole_note.py:16`, `tools/notes.py:35`)를 다 덮는다.

나중에 생성 쪽에 상한을 넣는다면 **렌더 상한 ≥ 생성 상한**으로 맞춘다. 반대로 두면
렌더가 생성 결과를 상시로 자르고, 잘린 것이 Langfuse에 안 보인다.

## 3. 프롬프트 캐시

**breakpoint 표시는 어디에도 없습니다.** `llm/caching.py` 는 프리필 순서(지시 → 근거 → 이력)만
정하고 `cache_control`·`ephemeral` 같은 표시는 레포 전체에 없다. gpt-5 계열의 자동 prefix
캐시에 얹혀 있다.

그래서 이 블록은 **캐시 prefix 안**이다 (`orchestrator/model.py:55` 에서 근거 SystemMessage로
이력 앞에 붙는다). 다만 한 세션 안에서 노트 내용은 안 변하므로, 요약 길이가 바뀌어도
턴 사이 캐시는 안 깨진다. 배포 시점에 한 번 prefix가 달라질 뿐이다.

**깨뜨리는 조건 하나만 지키면 된다: 자르기가 결정적이어야 한다.** 남은 개수·잘린 바이트
수·시각처럼 매번 달라지는 값을 마커에 넣으면 매 턴 prefix가 달라져서 캐시가 통째로
날아간다. `tools/catalog.py:139` 의 `TRUNCATED` 처럼 고정 문자열이면 안전하다.
그리고 `rendering/notes.py:18` 의 순서(요약 → 전사)는 그대로 둔다.

확인은 배포 뒤 `cache_hit_ratio` score로 한다.
