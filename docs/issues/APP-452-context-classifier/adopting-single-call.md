# 단일 호출안을 이 브랜치에 들이는 근거

`exp/align-surfaces`(dev+135)가 실측으로 만든 설계를 이 브랜치로 옮긴다. 설계 원본은
**그 브랜치 안에만 있다** — `git show exp/align-surfaces:docs/design/live-single-call.md`.
우리 트리에는 없으므로 상대 링크로 걸지 않는다.

여기는 **우리 트리에서 무엇이 왜 바뀌는지**와 **내가 먼저 짠 것 중 무엇이 남는지**만 적는다.
**계약으로 굳은 것은 `spec.md`가 갖는다** — shortlist v3의 세 축과 RRF, channel 이름,
`runKey` 형식이 거기 있다. 이 문서를 계약으로 읽지 마라.

표본은 전부 같다 — `meetings-sessions-88` 층화 8세션 · 발화 1,578 · cycle 628.

## 1. 결정 여섯과 그 근거

| 결정 | 왜 | 실측 |
|---|---|---|
| 한 cycle = 모델 한 번 | 캐스케이드는 "쉬운 cycle 은 분류만 한다"를 전제했는데 틀렸다 | link 호출 추정 38% 대 실측 66% · 생산 cycle 지연 1,822 → 3,658ms |
| 스키마가 모든 cycle 에서 같다 | 참조 enum 에 이번 cycle 값을 박으면 스키마가 매번 달라지고 그 뒤가 전부 캐시 무효 | enum 5→23→41 에서 read 0 · write 1,128→1,200. **캐시 없는 것보다 비싸다** |
| 지역 번호 | 문법에 값 대신 정책 상한만 넣어 스키마를 상수로 만든다 | 캐시 적중 **71.7%** (1,365,040 / 1,904,478) |
| 연산 enum 없음 | `creates` / `updates` 어느 배열이냐가 말한다. 규칙 대신 문법으로 막는다 | `anyOf` 를 넣었을 때 모델이 한 분기에 고정되어 델타를 통째로 잃었다 |
| 봉투는 관대, 항목은 엄격 | 배열을 `list[Proposition]` 으로 받으면 항목 하나가 cycle 을 죽인다 | — |
| role 은 간선 라벨 | 연산마다 role 을 강제하니 멀쩡한 명제가 죽었다 | **467 중 17.** 제약을 빼자 우리 몫 drop 13 → 0, 이후 네 회차 모두 0 |

## 2. 조용히 실패하던 것 아홉

지표만 봐서는 안 보인다. 대부분 오류도 경고도 없이 0 이나 빈 값을 낸다.

```
prompt_cache_key 가 binding 에서 버려짐        캐시가 영영 0
prompt_cache_key 가 64자 상한을 넘음           호출 전체가 400 (332건)
priority_cache_read 접두사를 안 읽음           걸려도 0 으로 보임
replay 가 임베딩을 안 넘김                     의미 축이 한 번도 안 돎
CLOSED 후보가 shortlist 칸을 점유              모델이 보는 후보가 절반
질문이 답변으로 덮임                           질문도 답도 사라짐 — drop 없이
항목 하나가 cycle 전체를 죽임                  봉투가 엄격했다
evidence role 이 노드를 죽임                   멀쩡한 명제 17건
모델이 안 받는 effort 값                       안 잡았으면 628 호출 400
```

`with_structured_output` 이 `bind()` 를 뚫고 바깥 kwargs 를 버린다. 캐시 키는 **안으로** 넘겨야 한다.

## 3. 내가 먼저 짠 것과의 관계

`69f9db7`부터 `197cca7`까지 여섯 커밋을 세 갈래로 가른다.

### 걷어낸다 — 실험이 실측으로 반증했다

| 내 것 | 왜 걷어내나 |
|---|---|
| `agent/live/model.py` 의 `RawModelOutput` + `strict=True` 전달 | 모델 계약이 `creates`/`updates` 로 바뀌었다. 6연산 discriminated union 은 `anyOf` 가 되고 그것이 실측에서 델타를 잃게 한 원인이다 |
| `schema.py` 의 `EvidenceRoleError` | role 제약 자체가 사라졌다. 정밀하게 분류할 대상이 없다 |
| codex P1 회귀 테스트 | 실험이 `test_live_context_aggregation.py` 를 다시 썼고, 지키던 role 제약이 없어졌다 |
| `application/services/live/{classification,budget,context,shortlist}.py` | 실험이 `live_dispatch/` 7파일과 `agent/live/` 14파일로 같은 일을 더 멀리 했다 |

`list[JsonValue]` 를 결함으로 본 것은 **절반만 맞았다.** 봉투가 관대한 것은 의도였고,
문제는 항목 스키마가 모델에게 안 간 것이었다.

### 남는다 — 실험이 안 건드린 축이다

| 내 것 | 왜 남나 |
|---|---|
| `agent/` 를 lane 별로 분리 + 독립 계약 | 실험은 `live/` 안만 바꿨다. `chatbot/` 분리와 계약은 그대로 산다 |
| 평가 장치를 테스트하던 단위 테스트 삭제 | 실험과 겹치지 않는다 |
| `Instructions`·`Grounding` NewType | live 는 `invoke.py` 로 빠지지만 analysis·chat 세 호출부는 그대로 `call_linked` 를 쓴다 |
| **`pg_trgm` 레인과 인출 채널** | 실험 `vectors.py` 가 명시한다 — "`pg_trgm`·`pgvector` 색인은 회의 **간** 검색과 지식그래프 연결이 필요로 하는 것이고 **그건 별개 작업**". live shortlist 는 in-process cosine 을 쓴다 |

### 확인된다 — 진단이 맞았다

캐시 접두사가 없다는 진단은 맞았고 실험이 이미 고쳤다. 다만 원인이 달랐다 —
메시지 순서가 아니라 **매 cycle 바뀌는 출력 스키마**였다. `invoke.py` 가 그 착오를 적어뒀다.

## 4. 우리 트리에서 바뀌는 것

```
application/interfaces/live/    errors · payloads · progress · runs · source  신설
application/services/live/      삭제 — live_dispatch/ 가 대신한다
application/services/live_dispatch/   candidates · deadlines · execution · models
                                      outcomes · service · validation
application/dto/                live_dispatch · live_transitions 신설
domain/                         entities/ledger · value_objects/live_dispatch 신설
infrastructure/agent/live/      wire(옛 schema) · output · project · invoke · retrieve
                                vectors · graph · state · resolve · classifier · context
                                render · transformation · validation
infrastructure/persistence/live_context/   repository · ledger · statements · transitions
                                           reconciliation/{attempts,progress}
infrastructure/server/          live_context · live_context_mapping · live_context_payload
                                schemas/live_context
infrastructure/observability/   live_classifier · live_dispatch
infrastructure/workers/         live_dispatch
infrastructure/llm/             failures 신설 · tokenizer 교체
```

`agent/live/` 는 실험 판으로 통째로 갈아끼운다. 파일 단위로 고르면 `output` ↔ `project` ↔
`wire` 의 지역/전역 번호 계약이 어긋난다 — 셋이 한 덩어리다.

## 5. 남는 충돌 넷

자동 병합이 안 되는 자리다. 실험 것을 취하되 우리 구조에 맞춘다.

| 파일 | 무엇이 다른가 |
|---|---|
| `infrastructure/container.py` | 실험은 live worker·ledger·repository 를 조립한다. 우리는 거기에 `_index`/`_search` 레인 조립이 더 있다 |
| `agent/analysis/section.py` | 우리가 `instructions()`·`grounding()` 으로 바꿨고, 실험은 tokenizer 를 바꿨다 |
| `infrastructure/llm/tokenizer.py` | 실험이 special token 리터럴 거부를 고쳤다(codex P2). 우리 것은 옛 판 |
| `config/prompts.yml` | 실험이 단일 호출 프롬프트로 다시 썼다 |

## 6. 아직 안 정한 것

실험이 명시적으로 남겨둔 것이다. 우리가 정하지 않는다.

```
analysis         출력의 약 70%(추정). effort=none 이라 유일한 사고 자리
CLOSE mode       RETRACT 0 / 1,455. 세 mode 중 하나가 사문
answers          RESOLVE 4 / 1,455 = 0.3%. 질문 81건이 거의 안 닫힌다
INSIGHT          출력의 36~44%
```

넷 다 **루브릭 채점 뒤에** 정한다. 지금까지 잰 것은 전부 「안 틀렸다」이지 「맞다」가 아니다.
정확도를 한 번도 안 쟀다.

## 7. 실제로 한 것

```
live 표면        agent/live/ 14파일 · live_dispatch/ 7파일 · interfaces/live/ 8파일
                 persistence/live_context/ 7파일 · server/live_context* 4파일
                 observability/live_* 2파일 · workers/live_dispatch
analysis         section·state·analyzer·runtime·timeouts + domain/entities/ledger
llm              failures 신설 · models·registry 에 max_retries·service_tier · tokenizer 교체
마이그레이션      0007 live_context_dispatch (실험) → 0008 transcript_trigram (우리 것을 내림)
```

우리 것을 다시 얹은 자리 넷이다.

| 자리 | 무엇 |
|---|---|
| `agent/analysis/section.py` | 실험 판 + `instructions()`·`grounding()` 타입. `_grounding` 반환이 `Grounding` |
| `infrastructure/container.py` | 실험 판 + `_index`/`_search` 레인 조립 |
| `infrastructure/llm/prompts.py` | 우리 판 + 실험의 `ResolvedPrompt.version` (본문 sha256) |
| 테스트 경로 | 실험 테스트가 쓰는 `agent.*` 옛 경로를 `agent.chatbot.*` 로 |

### 테스트를 최소화했다

실험 테스트가 우리가 지웠던 평가 장치 테스트를 되살렸다. 같은 기준으로 다시 걷었다 —
제품 코드를 거치지 않고 채점 도구와 스크립트를 재는 것들이다.

```
tests/unit/llmops/       2,157줄 · 205개
tests/unit/evaluation/   2,116줄 · 163개
──────────────────────────────────────
합                       4,273줄 · 368개
```

`tests/evaluation/` 은 그대로 둔다. 출력이 충분히 좋은지 재는 유일한 계층이다.

### 브리틀한 단언 하나를 없앴다

`test_migrations.py` 가 `LATEST_REVISION = "0007"` 을 박아두고 있었다. 마이그레이션을 더할
때마다 무관한 테스트가 빨개진다. `migrations/versions/` 의 마지막 파일에서 읽게 했다.

### 검사 넷

```
ruff · ruff format          통과
mypy                        485 files
import-linter               8 kept · 0 broken
pytest                      1,786 passed · 10 skipped · 183 deselected · 1 xfailed
```

## 8. 도입 뒤 리팩터링

실험을 들이고 나서 쪼개는 선(250줄)과 폴더 직속 선(8개)을 넘은 것을 정리했다.
**둘 다 넘은 것이 없다** — 예외 하나만 이유를 코드 옆에 남겼다.

| 무엇 | 전 | 후 |
|---|---|---|
| `observability/metrics.py` | 372 | `metrics/` — `metrics 266` · `report 150` · `names 37` · `units 41` |
| `presentation/schemas/analysis.py` | 347 | `analysis 275` · `analysis_ledger 165` |
| `infrastructure/container.py` | 324 | `container/` — `__init__ 197` · `lanes 122` · `adapters 101` · `config 34` |
| `server/live_context.py` | 270 | `244` + `live_context_responses 98` |
| `live_dispatch/service.py` | 277 | `273` — **안 쪼갠다.** tick 한 줄의 순서라 가르면 파일 둘에 걸쳐 읽힌다 |
| `agent/live/` 직속 | 14 | 3 + `contract/` · `inputs/` · `reading/` |
| `observability/` 직속 | 9 | 5 + `metrics/` |

`metrics` 를 쪼개면서 로그가 나오는 모듈 이름이 바뀌었다. **로그 이름은 바깥 표면이라**
`report.py` 가 `metrics` 로거를 그대로 쓴다. 파일을 쪼갰다고 운영 대시보드가 깨지면 안 된다.

### 자리를 옮긴 셋

| 무엇 | 어디로 | 왜 |
|---|---|---|
| `infrastructure/context.py` | `application/services/turn_context.py` | 턴 안에서 중복 조회를 막는 **처리 정책**이고 프레임워크를 안 쓴다 |
| `infrastructure/server/auth.py` | `server/__init__.py` | 헤더 이름 상수 하나짜리 파일이었다 |
| `config/{policies,live_context}.py` · 3 yml | `infrastructure/policies/` | 환경(배포마다 다른 값)과 정책값(바뀌면 결과가 바뀌는 값)은 바뀌는 이유가 다르다 |

### 죽은 필드를 살렸다

`RetrievedHit.channels` 를 달아놓고 읽는 곳을 안 만들었다. `observability/retrieval.py` 가
레인별 개수를 한 줄로 남기고 `tools/transcripts.py` 가 부른다. 질의도 결과 본문도 안 싣는다.

### 브리틀한 단언을 하나 더 없앴다

`test_chat_metrics.py` 가 `TurnMetrics._emit` 을 패치하고 있었다. 그 테스트가 보는 것은
「관측이 터져도 스트림이 산다」이므로 그 보호막인 `report.emit` 의 안쪽을 겨누게 옮겼다.

### 검사 넷

```
ruff · ruff format          통과
mypy                        498 files
import-linter               8 kept · 0 broken
pytest                      1,786 passed · 10 skipped · 183 deselected · 1 xfailed
```
