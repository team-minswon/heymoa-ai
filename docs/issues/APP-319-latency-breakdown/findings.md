# 채팅 턴 지연 60~135초 — 층별 계측 결과

**결론부터.** 60~135초 턴은 실재하고, 그 대역의 채팅 턴은 **전부 도구를 2~7번 돈 턴**이다.
그 턴들의 첫 토큰까지 시간은 1.4~11.2초로 **총 소요의 1~14%**뿐이다. 8초짜리 첫 토큰을
줄이는 것과 60~135초를 줄이는 것은 **같은 문제가 아니다.**

축이 통째로 틀리지는 않았다. effort는 첫 호출만이 아니라 루프의 **모든** 모델 호출에 걸리기
때문이다. 다만 "첫 토큰이 느리다"를 고치면 60~135초가 준다는 전제는 틀렸다.

## 1. 느린 턴 표본 (태스크 1)

Langfuse의 `total_seconds` 점수 299건 전수다. 조회 명령은 이 문서 맨 아래에 있다.

| | 값 |
|---|---|
| 전체 분포 | p50 6.1초 · p90 44.9초 · p99 134.7초 · 최대 536.1초 |
| 60~135초 대역 | 17건 |
| 확인한 상위 표본 | 12건 (feature를 trace metadata로 갈랐다) |

상위 12건을 `feature`로 가르면 두 무리로 깨끗하게 갈린다.

| feature | total_s | ttft_s | tools | ttft 비중 |
|---|---|---|---|---|
| chat | 536.1 | 1.4 | 7 | 0.3% |
| chat | 134.7 | 11.2 | 2 | 8% |
| chat | 115.7 | 3.2 | 4 | 3% |
| chat | 109.4 | 4.3 | 3 | 4% |
| chat | 99.8 | 1.6 | 3 | 2% |
| chat | 86.7 | 5.2 | 4 | 6% |
| chat | 78.7 | 3.4 | 3 | 4% |
| analysis | 151.5 | 33.1 | 0 | 22% |
| analysis | 131.7 | 15.0 | 0 | 11% |
| analysis | 129.7 | 21.1 | 0 | 16% |
| analysis | 83.1 | 26.1 | 0 | 31% |
| analysis | 79.3 | 20.9 | 0 | 26% |

읽히는 것이 셋이다.

1. **60~135초 대역의 절반은 채팅이 아니라 분석이다.** `feature=analysis`는 전사 전체를
   섹션별로 도는 배치라 원래 길다. 이슈가 말한 "채팅 한 턴"과 다른 것이다
2. **채팅 쪽 느린 턴은 전부 도구 턴이다** (tools 2~7). tools=0인 느린 채팅 턴은 표본에 없다
3. **승인 대기가 아니다.** 표본 전부 `ttft_seconds`가 있어서 첫 토큰까지는 갔고,
   `tool_roundtrips`가 0이 아니다. spec 「되돌리는 조건」의 첫 줄(승인 대기·타임아웃이면
   축을 버린다)은 **발동하지 않는다**

문제로 보고된 `first_token_ms=8359 total_ms=9514 tools=0` 한 줄은 p50(6.1초) 근처의
평범한 턴이었다. 그 턴을 아무리 재도 60~135초는 안 나온다. 두 문제를 갈라야 한다.

## 2. 8초가 어디서 나오나 (층별)

이번에 로그 한 줄에 층이 여섯 늘었다. 배포 전이라 **아래 필드의 운영 실측은 아직 없다.**
지금 숫자로 말할 수 있는 것은 Langfuse가 이미 갖고 있던 두 층(첫 토큰까지 / 그 뒤)까지다.

| 필드 | 무엇을 담나 | 지금 값 |
|---|---|---|
| `entry_ms` | 세션 열기, 그래프 컴파일, checkpoint 로드, 그래프 진입 | 미측정 (배포 뒤) |
| `ttft_context_fetch_ms` | 첫 토큰까지의 프롬프트 resolve + 근거 블록 조회 | 미측정 |
| `ttft_assemble_ms` | 첫 토큰까지의 bind_tools + 이력 접기 | 미측정 |
| `ttft_model_ms` | 첫 토큰까지 남은 몫. 모델 추론 + 노드 사이 오버헤드 | 미측정 |
| `tool_ms` | 도구 실행. 허용 판정과 거절은 안 들어간다 | 미측정 |
| `residual_ms` | 잰 층의 합과 총소요의 차이. 승인 대기·checkpoint 저장 | 미측정 |
| `reasoning_tokens` | 추론에 태운 출력 토큰 | 미측정 |
| `first_token_ms` (기존) | 첫 토큰까지 전부 | 채팅 p50 **약 6초**, 느린 턴 1.4~11.2초 |
| `total_ms` (기존) | 턴 전체 | p50 6.1초 · p90 44.9초 · p99 134.7초 |

**뺄셈을 쓰지 않은 이유가 여기서 확인된다.** 기존 stage 셋은 턴 전체 누적이라, 도구를
7번 돈 536초 턴에서 `first_token_ms − context_fetch_ms − assemble_ms`는 음수가 난다.
첫 토큰 시점 스냅샷(`ttft_*`)이 그것을 막는다.

## 3. 무엇을 얼마나 낮추면 무엇을 잃나

**축을 아직 안 흔들었다.** 아래 "줄어드는 것"은 위 표본에서 읽히는 상한이고, 실측은
`scripts/measure_chat_latency.py`를 운영 키로 한 번 돌려야 채워진다. 품질 열은
`tests/evaluation/chatbot/test_quality.py` 6케이스를 effort별로 한 번씩 돌려 채운다.

| 무엇을 낮추나 | 몇 초가 줄 것 같나 | 무엇을 잃나 (품질) | 근거 |
|---|---|---|---|
| effort `low` → `minimal` | 도구 턴은 호출마다 걸려서 가장 크다. tools=4면 모델 호출 5번 전부 짧아진다 | 판단이 필요한 자리가 약해진다. workspace profile은 "검색할지 넘길지"를 고르는 것이 품질이다 | `reasoning_tokens`가 배포 뒤 이 값을 설명한다 |
| 모델 gpt-5 → gpt-5-mini | note profile이 이미 mini다. meeting·workspace만 남는다 | 최종 답을 쓰는 자리라 가장 크게 잃는다. `profiles.yml` 주석이 "내리지 않는다"고 못박아 뒀다 | 미측정 |
| 전사 주입량 상한 | `first_token_ms`에만 걸린다. 느린 턴의 1~14%가 상한이다 | 근거가 잘려서 답이 노트를 못 짚는다 | `whole_note.py`가 지금 상한이 없다 |
| **도구 왕복 줄이기** | **여기가 제일 크다.** 느린 턴의 86~99%가 첫 토큰 뒤다 | 검색을 덜 돌면 근거가 얕아진다 | 위 표의 tools 열 |

**표본이 가리키는 것은 마지막 줄이다.** effort와 전사 길이는 이 이슈가 정한 축인데,
느린 턴을 만드는 것은 도구 루프다. 후속 이슈는 그쪽으로 판다.

## 4. 캐시 상태

`cache_hit_ratio`는 프리필이 있는 턴에만 붙는다. 표본의 채팅 턴은 0.57~0.81로 프리필의
절반 이상이 캐시에서 읽히고 있었다. 분석 턴에는 이 점수가 아예 없다.

측정 스크립트는 행마다 `prefill_tokens`와 `cache_read_tokens`를 같이 적고, 표에는 평균이
아니라 중앙값과 최소·최대를 적는다. 축은 섞어서 돌아서, 나중에 돈 축이 캐시 덕을 보는
일이 없게 했다.

**설계와 달라진 것이 하나 있다.** spec은 "첫 회차를 cold로 적고, 그 행에 `cache_read`가
있으면 버린다"였다. 구현하고 보니 축이 같은 노트를 쓰기 때문에 **둘째 칸부터는 첫 회차가
이미 데워져 있고**, 규칙대로면 그 행이 전부 버려져서 cold 열이 칸 대부분에서 빈다.
그래서 cold·warm을 회차 번호가 아니라 **관측한 `cache_read_tokens`로 가르게 바꿨다.**
버리는 행이 없어지고 라벨이 참이 된다. spec이 말한 "근거 블록 맨 앞에 유니크한 한 줄을
넣어 cold를 만든다"는 리트리버에 손을 대야 해서 안 했다.

## 5. 안 된 것

- **운영 층별 실측.** 새 필드가 배포되기 전이다. 배포 뒤 같은 조회를 다시 하면 채워진다
- **축 실측.** `scripts/measure_chat_latency.py`는 `MEASURE_WORKSPACE_ID`·`MEASURE_NOTE_IDS`와
  실제 heymoa-server가 있어야 돈다. 이 세션에서는 안 돌렸다 (과금되고 대상 데이터가 없다)
- **품질 비교.** effort별 골든셋 실행이 위 실측과 짝이라 같이 남았다
- **느린 턴의 대화 이력 길이.** score에 `run_key`가 안 실려서 trace를 한 번 더 조회해야 하고,
  전수 조회에서 API가 429를 냈다. 표본 12건까지만 `run_key`를 확인했다
- **`profiles.yml`은 안 바꿨다.** 이 이슈는 표까지다. 기본값 변경은 ADR 한 장과 함께
  후속 이슈에서 간다

## 조회 명령

```python
# Langfuse public API. 키는 .env에 있다 (LANGFUSE_BASE_URL·PUBLIC·SECRET).
GET {base}/api/public/scores?name=total_seconds&limit=100&page={n}   # 299건, 3페이지
GET {base}/api/public/scores?name=ttft_seconds&limit=100&page={n}
GET {base}/api/public/scores?name=tool_roundtrips&limit=100&page={n}
GET {base}/api/public/scores?name=cache_hit_ratio&limit=100&page={n}
GET {base}/api/public/traces/{traceId}                               # metadata.feature·run_key
```

`traceId`로 위 넷을 조인하면 표 2가 나온다. 전수 trace 조회는 429가 나서 상위 12건만 했다.
