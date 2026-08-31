# 전환 판정 — 게이트웨이를 지나게 한 뒤 무엇이 달라졌나

[APP-517 기준선](../APP-517-transition-baseline/report.md)이 대조 대상이다. 그 보고서가
정한 판정을 그대로 쓴다 — **"미리 실패하던 것을 뺀 나머지가 그대로 통과하고, 그 미리
실패하던 것이 더 나빠지지 않는다."**

- 환경: 로컬 · 워크트리 `feat/app-520/gateway-cutover` · `GATEWAY_BASE_URL` 이 게이트웨이를
  가리키고 `LLM_API_KEY` 가 게이트웨이 키다. **기존 provider 키는 환경에 없다**
- 게이트웨이 사용액: 이 판정에 쓴 것을 포함해 누적 $0.318
- 재실행: 각 절의 명령 그대로

## 1. 분석 골든셋과 검색 — 기준선과 같다

```
uv run pytest -m eval tests/evaluation/analysis tests/evaluation/retrieval -q
```

| | 기준선 | 전환 뒤 |
|---|---|---|
| 결과 | 68 passed · 2 failed · 16 skipped | **68 passed · 2 failed · 16 skipped** |
| 소요 | 44.7s | 42.3s |
| 실패 항목 | `long-commerce-release` 의 `decisions_present`·`evidence_supports_item` | **같음** |

실패한 둘이 기준선에서 실패하던 바로 그 둘이다. 검색 대표 질의도 두 검사 모두 통과라
기준선 그대로이고 재색인은 하지 않았다.

## 2. 채팅 골든셋 — 기준선이 없어서 만들었다

기준선 보고서는 채팅을 안 쟀다. 그래서 `proj-42`(전환 전)에 허용 목록만 채워 같은 명령을
돌려 대조군을 만들었다.

```
uv run pytest -m eval tests/evaluation/chatbot/test_quality.py -q
```

| 구성 | 표본 | 실패 |
|---|---|---|
| 전환 전 (`proj-42`) | 2 | 9 · 9 — 같은 집합 |
| 전환 뒤 · 검색 블록을 이력 뒤로 | 3 | 11 · 10 · 10 — 늘 그 9건을 넘겼고 넘긴 항목이 매번 달랐다 |
| 전환 뒤 · 그 커밋만 되돌림 | 3 | **9 · 9 · 9 — 전환 전과 같은 집합** |

**이것 때문에 `1c02ba6` 을 되돌렸다.** 근거가 질문과 도구 결과 뒤로 가면 도구를 고르는
판단이 근거를 못 보고, 그 흔들림이 도구 선택과 근거 충실성 규칙에서 드러난다.
접두사 이득을 되찾는 길은 남아 있다 — 블록에서 턴마다 바뀌는 부분과 안 바뀌는 부분을
가르는 것인데, spec 에 없는 설계라 이 이슈에서 하지 않았다.

`test_responses_api.py` 와 `test_generation_quality.py` 는 전부 통과한다. 응답 API 배선과
스트리밍은 전환으로 달라지지 않았다.

## 3. live 분류 — 데드라인 안이고 캐시는 더 걸린다

```
uv run pytest -m eval tests/evaluation/live_context/test_public_smoke.py -q
```

| 지표 | 기준선 | 전환 뒤 |
|---|---|---|
| 모델 호출 | 평균 1,809ms (n=10) | p50 1,991ms · 최대 3,932ms (n=20) |
| 캐시 읽기 비율 | 81.9% | **99.9%** |
| 호출 실패 | — | **0건. 20건 전부 `outcome: ok`** |

**`require_parameters` 를 켠 채로 404 가 하나도 안 났다.** 구현 회차가 가장 크게 걱정한
자리이고, 게이트웨이에 실제 요청 모양(추론 + 엄격 스키마 + 캐시 키 + 출력 상한 +
`require_parameters`)을 직접 쏴서도 통과를 먼저 확인했다.

호출당 최대가 3.9초라 `live` 의 cycle 데드라인 안에 든다. 다만 **cycle 전체를 잰 것이
아니라 모델 구간만 잰 것이다** — 아래 한계를 보라.

판정 규칙 자체는 `evaluationPassed: false` 다. 기준선 보고서가 이 smoke 를 "전환 전부터
실패 상태(품질 드리프트, 별건)"로 기준선에서 제외했고, 그 상태 그대로다.

**판정자가 전환 때문에 한 번 죽었고 이 이슈에서 고쳤다.** 판정자 모델이 Google 계열이라
서비스 허용 목록(`openai`·`azure`)을 싣고 나가면 404 였다. 채팅 판정자는 이미 레지스트리를
우회하고 있었고 live 만 안 그랬다. 둘을 같은 자리로 모았다 — `tests/evaluation/judges.py`.

## 4. 짝 검사 — 하나 고쳤고 셋은 전환 전부터 빨갛다

```
docker build -f infra/Dockerfile -t heymoa-ai:local .
uv run pytest -m "pair and not eval" -q
```

| | 전환 전 (`proj-42` + 허용 목록) | 전환 뒤 |
|---|---|---|
| 결과 | 4 failed · 11 passed | **3 failed · 12 passed** |
| 실패 | `test_auth_recovery` 2건 · `test_concurrency_clamp` · `test_live_lane` | 같은 것에서 `test_concurrency_clamp` 가 빠짐 |

`test_concurrency_clamp` 는 이 이슈가 고쳤다(manifest 경로 주입). 남은 셋은 전환 전에도
같은 자리에서 실패한다 — `validate_discovery` 가 heymoa-server 가 준 discovery 의 불변식을
거절하는 자리이고, 이 브랜치는 discovery DTO 도 수집 경로도 검증 규칙도 안 건드렸다.
**별도 이슈로 판다.**

## 한계

- **live cycle 전체를 실회의로 재지 않았다.** 기준선의 cycle 지연(평균 2,435ms)은
  integration 스택의 실회의 로그에서 나온 값인데, 여기서는 그 스택을 띄울 실회의가 없었다.
  잰 것은 모델 구간뿐이라 "cycle 이 데드라인을 넘겨 되돌아가는 빈도"는 **판정하지 못했다.**
  배포 뒤 그 지표를 같은 방법으로 봐야 한다
- 채팅 대조군의 표본이 각 2~3회다. 실패 집합이 매번 같아 판정에는 충분했지만,
  1~2건 차이를 다투는 다음 변경에는 표본을 늘려야 한다
- 사설 eval(pinned semantic quality)은 승인 환경 전용이라 여기서도 미실행이다
- 비용은 토큰이 아니라 게이트웨이 누적 사용액으로만 기록했다. 자리별 분해는 관측
  재연결([APP-521](https://linear.app/minswon/issue/APP-521))이 갖는다
