# insights 섹션 25초 타임아웃으로 인한 프로덕션 분석 전량 실패

**종류**: 구현

프로덕션 분석이 2026-08-01 04:27부터 전부 실패한다. `generate-insights`가 정확히 25.00초에
잘리고, 재시도 1회까지 실패해 한 건당 51초를 태운 뒤 사용자는 아무것도 못 받는다.
insights만 자기 예산을 못 지키는데 예산은 세 섹션이 공유하는 기본값 하나뿐이다.

## 지금 어떻게 생겼나 <!-- surveyor -->

| 파일 | 지금 무엇을 하나 |
|---|---|
| `src/heymoa/infrastructure/config/sections.yml` | 섹션 셋과 예산을 갖는다. `limits.retry: 1`, `limits.timeout_seconds: 25`. 세 섹션 모두 자기 값을 안 적어 25를 쓴다. `depends_on`이 비어 셋이 병렬로 돈다 |
| `src/heymoa/application/policies/sections.py` | `AnalysisLimits`(기본)와 `SectionPolicy.retry`·`timeout_seconds`(섹션별, `None`이면 기본). `limits_for(section)`이 덮어쓰기를 계산한다. **이 이슈가 필요로 하는 조절점이 이미 다 있다** |
| `src/heymoa/infrastructure/agent/analysis/section.py` | 노드 본문. `async with asyncio.timeout(limits.timeout_seconds)`로 모델 호출 한 번을 감싼다. 25.00초 절단이 나오는 자리 |
| `src/heymoa/infrastructure/agent/analysis/__init__.py` | 섹션마다 `add_node(..., retry_policy=retry_policy(limits))`. `limits`는 `policy.limits_for(section)`이라 섹션별 값이 노드와 재시도 정책 양쪽에 흐른다 |
| `src/heymoa/infrastructure/agent/analysis/timeouts.py` | `worth_retrying`이 타임아웃을 **재시도 대상으로** 본다. 그래서 최악 시간이 예산의 두 배가 된다 |
| `src/heymoa/infrastructure/agent/analysis/analyzer.py` | 섹션이 하나라도 비면 `_complete`가 던진다. 부분 성공을 안 내보낸다 |
| `src/heymoa/application/services/transcript_analysis.py` | 분석 한 건의 수명. advisory lock(`SingleFlight`)을 잡고 돌며, 실행 중 같은 `analysisId` 재요청은 로그만 남기고 return한다 |
| `src/heymoa/infrastructure/llm/models.py` | provider 클라이언트 `REQUEST_TIMEOUT_SECONDS = 120`. 노드 예산 60은 이 안쪽이다 |
| `tests/unit/infrastructure/config/test_policies.py` | 배포되는 yml이 실제로 파싱되는지 보는 자리. 값은 아직 안 본다 |
| `tests/unit/infrastructure/agent/analysis/test_sections.py` | 섹션별 **재시도**가 노드까지 닿는 것은 고정돼 있다. 섹션별 **타임아웃**은 고정돼 있지 않다 |

건드리면 같이 흔들리는 것은 `sections.yml`의 주석이다. 거기 "분석은 15~30초 안에 끝나야
한다"가 두 번 적혀 있고, `depends_on`을 비우는 것과 `retry: 1`이 그 예산에서 나온 결정이라고
써 있다. 60을 넣으면 그 문장이 데이터와 어긋난 채 남는다.

```mermaid
flowchart LR
    START[전사 도착] --> O[generate-overview<br/>7.3s]
    START --> A[generate-action-items<br/>8.0s]
    START --> I[generate-insights]
    O --> C{세 섹션이<br/>다 찼나}
    A --> C
    I -.->|25.00s 절단<br/>재시도 1회도 절단| X[실패 callback]
    C -->|아니오| X
    X --> U[사용자는 아무것도 못 받음]
```

## 확인 못 한 것 <!-- surveyor -->

- **insights의 참 지연 분포.** Langfuse에 붙지 못했다(`.env`의 키를 읽는 셸 명령이 권한에
  막혔다. 보존 기간 문제는 아니다). 60의 유일한 출처는 **재작성 전** 성공 실행 한 점(52.7초)이고,
  지금 그래프의 p95는 모른다. 25초 절단이 관측치를 자르고 있어서 지금 코드로는 잴 수도 없다
- **왜 insights만 느린가.** action_items와 모델(gpt-5)·effort(low)·입력 전사가 같은데 8.0초와
  25초 초과로 갈린다. 차이는 `instruction`과 Langfuse의 `analysis/insights` 프롬프트뿐이다.
  프롬프트가 출력을 길게 요구하고 있으면 원인이 거기다. 프롬프트 본문을 못 봤다
- **12/17이 전부 25.00초 절단인지.** 다른 실패 모드가 섞였는지는 프로덕션 로그를 못 봐서 모른다
- **heymoa-server 워치독의 재요청 주기.** 이 주기가 최악 시간보다 짧으면, 도는 동안 온 재요청이
  advisory lock에 막혀 callback 없이 사라진다. 남의 리포라 안 열었다
- **배포 시 SIGTERM.** 인메모리 `BackgroundTasks`라 도는 분석이 통째로 사라지고 실패 callback도
  안 나간다. ECS `stopTimeout`과 graceful shutdown 설정을 이 레포에서 못 찾았다
- 반대로 **닫힌 것**: HTTP·ALB·ASGI는 안 물린다. 202를 먼저 내고 배경으로 돌리며, 계약의
  타임아웃 표에 분석 경로가 아예 없다(SSE 60초 유휴와 승인 10초 둘뿐이다). 다음 사람이 다시
  파지 않아도 된다

## 하려는 것과 하지 않는 것 <!-- designer -->

**한다**

- `sections.yml`의 `insights` 블록에만 `timeout_seconds: 60`을 단다. `limits`의 25는 그대로 둔다
- 섹션별 타임아웃이 정책 계산에서 끝나지 않고 **노드의 `asyncio.timeout`까지 닿는다**는 것을
  테스트로 고정한다. 지금은 재시도만 고정돼 있다
- 배포되는 `sections.yml`의 실효 예산(insights 60, 나머지 25)을 테스트로 고정한다
- `sections.yml` 주석의 "15~30초 예산"을 지금 값과 맞춘다

**안 한다**

- **전체 `limits.timeout_seconds`를 안 올린다.** 나머지 둘은 25초로 충분하고, 올리면 그 둘의
  실패가 늦게 드러난다
- **재시도를 안 건드린다.** insights 최악은 60 + 백오프 + 60 ≈ 121초가 된다. 근거는 아래
  「검토한 다른 안」의 C안이다
- **부분 성공을 안 만든다.** overview와 action_items가 멀쩡히 끝나도 insights가 실패하면 결과는
  0이다. 사용자가 아무것도 못 받는 진짜 이유가 이것이지만, 계약에 부분이라는 상태가 없어서
  콜백 스키마 변경이 필요하다. 이 이슈의 한 줄짜리 완화와 크기가 다르다 → 후속 이슈
- **전사 분할 요약을 안 한다.** 원인이 전사 길이인지 프롬프트인지 아직 못 갈랐다 → 후속 이슈
- **분석 전체 예산을 다시 정하지 않는다.** 이번에는 insights 한 섹션만 예외로 두고, 예산 자체를
  다시 세우는 것은 실측이 붙은 뒤에 한다

## 설계 <!-- designer -->

`sections.yml`의 `insights` 블록에 한 줄을 더한다. 예산을 바꾸는 데는 코드가 안 필요하다 —
`SectionPolicy.timeout_seconds`와 `AnalysisPolicy.limits_for`가 이미 그러라고 있는 조절점이고,
`build_analysis_graph`가 그 결과를 노드와 재시도 정책 양쪽에 넘긴다.

```yaml
  - key: insights
    timeout_seconds: 60   # 여기 한 줄만 더한다
```

**코드 한 줄이 같이 갔다.** 이 예산으로 잘린 실행을 테스트로 재현하다가, `asyncio.timeout`이
사유 없는 예외를 던져서 server에 빈 실패 사유가 나가는 것을 발견했다. `analyzer.py`가
`str(exc) or type(exc).__name__`으로 채운다. 예산과는 별개 결함이지만, 예산을 올려 놓고
타임아웃 경로를 그대로 두면 이번 장애가 재발했을 때 사유가 또 비어 있게 된다.

이 변경은 **그 자체로 관측 도구이기도 하다.** 25초 절단이 걷히면 Langfuse에 insights의 참
지연이 처음으로 남는다. 그 분포가 나오면 60을 다시 정하거나 원인을 프롬프트로 좁힌다.

```mermaid
flowchart LR
    START[전사 도착] --> O[generate-overview<br/>예산 25s]
    START --> A[generate-action-items<br/>예산 25s]
    START --> I[generate-insights<br/>예산 60s]
    O --> C{세 섹션이<br/>다 찼나}
    A --> C
    I --> C
    C -->|예| S[성공 callback]
    C -->|아니오| X[실패 callback<br/>최악 121s]
```

## 검토한 다른 안 <!-- designer -->

| 안 | 좋은 점 | 안 고른 이유 |
|---|---|---|
| A. insights만 60 (고름) | 한 줄. 코드 변경 없음. 다른 섹션의 실패가 계속 25초에서 드러난다 | — |
| B. `limits.timeout_seconds`를 60으로 | 더 간단하다 | overview·action_items의 회귀가 25초가 아니라 60초에서 드러난다. 셋의 예산을 한 값으로 묶는 것이 애초의 원인이다 |
| C. insights에 `timeout_seconds: 60` + `retry: 0` | 최악이 121초가 아니라 60초. 워치독 무응답 창이 지금보다 짧아진다 | 섹션 재시도가 provider 429·5xx를 먹는 유일한 장치다. [분석 동시 실행 상한 없음](../../decisions/2026-07-31-no-analysis-concurrency-cap.md) ADR이 상한을 안 두는 근거로 이 재시도를 명시적으로 든다. 타임아웃 재시도가 실제로 성공한 비율을 모르는 채 없애면 그 ADR의 전제를 조용히 깨뜨린다. 121초는 **실패하는 실행만** 길어지는 것이라 되돌리기 싸다 |
| D. 전사를 2~3조각으로 갈라 병렬 요약 (APP-298이 이미 고른 대책) | 길이가 원인이면 이것이 근본이다. 예산 15~30초를 지킬 수 있다 | 원인이 길이인지 프롬프트인지 아직 못 갈랐다(action_items가 같은 전사로 8초다). 크고, 되돌리기 비싸다. 60초로 관측이 열린 뒤에 판단한다 |
| E. insights 프롬프트·모델을 바꿔 빠르게 | 원인이 프롬프트면 상한 올리기보다 싸다 | 프롬프트 본문을 아직 못 봤고, 바꾸면 출력 품질이 같이 흔들려 이번 장애 복구와 섞인다 |
| F. 부분 성공 callback | 사용자가 두 섹션이라도 받는다 | 계약에 부분 상태가 없다. 콜백 스키마 변경은 이 이슈보다 크다 |

## 어떻게 검증하나 <!-- designer -->

| 계층 | 무엇으로 | 대역인가 실물인가 |
|---|---|---|
| application (`src/heymoa/application/policies/sections.py`) | 단위 | 실물 `sections.yml`을 로드해 `limits_for`의 결과를 본다. 값을 테스트가 다시 적으면 배포되는 파일이 안 지켜진다 |
| infrastructure (`agent/analysis`) | 단위 | 가짜 모델과 가짜 프롬프트. 실제 60초를 기다릴 수 없으므로 예산을 0.05초로 줄여 섹션별 값이 노드까지 닿는지를 본다 |
| adapter 밖 (프로덕션) | 관측 | 실제 회의 전사. 명령으로 못 가린다. Langfuse의 `section:insights` 지연 분포와 `outcome`을 본다 |

## 테스트 케이스 <!-- designer -->

| # | 무엇을 넣으면 | 무엇이 나와야 하나 | 갈래 |
|---|---|---|---|
| 1 | 배포되는 `sections.yml`을 로드한다 | `limits_for(insights).timeout_seconds == 60`, overview·action_items는 25 | 정상 |
| 2 | 섹션이 `timeout_seconds`를 안 적는다 | `limits.timeout_seconds`가 그대로 실효값이 된다 | 경계 |
| 3 | 섹션 A 예산 0.05초, 섹션 B 예산 5초. 모델이 0.2초 걸린다 | A만 잘리고 B는 결과를 채운다. 섹션별 값이 노드의 `asyncio.timeout`까지 닿는다는 뜻이다 | 경계 |
| 4 | 위 상태에서 A가 재시도까지 잘린다 | `AnalysisTimeoutError`로 올라오고 `TIMEOUT` 코드가 나간다. B의 결과는 안 나간다 | 실패 |
| 5 | 섹션 예산이 0 또는 음수 | 로드가 `ValidationError`로 거절한다. 기본값으로 조용히 떨어지지 않는다 | 실패 |

## 걸쳐 있는 것 <!-- designer -->

| 무엇 | 어떻게 되나 |
|---|---|
| 계약 (openapi3-ai.yml) | 안 바뀐다. 분석 경로에는 호출자 타임아웃이 없고, 202를 먼저 낸 뒤 배경으로 돈다. 실패 코드도 `TIMEOUT` 그대로다 |
| 관측 (Langfuse · 로그) | **여기가 이 변경의 값이다.** 25초 절단이 걷혀 insights의 참 지연이 처음으로 남는다. 재시도 경고(`재시도한 섹션이 있습니다`)와 `실행 지표`의 `total_ms`가 같이 늘어난다 |
| 비용 (토큰 · 과금되는 실행) | 성공하는 실행의 비용은 그대로다(같은 호출이 끝까지 갈 뿐). 실패하는 실행은 gpt-5 × 긴 전사 호출이 60초짜리로 두 번이라 지금보다 비싸다 |
| 시크릿 (`toolCredentials` 경로) | 안 걸린다. 분석 경로에는 도구 자격 증명이 없다 |
| 다른 서비스 | heymoa-server 워치독의 재요청이 막히는 창이 51초에서 121초로 넓어진다. 주기를 모른다(「확인 못 한 것」) |
| 문서 | `sections.yml` 주석의 "15~30초 예산"이 지금 값과 어긋난다. 같은 커밋에서 고친다. APP-298 이슈 폴더의 설계 문서는 굳은 기록이라 안 고친다 |

## 되돌리는 조건 <!-- designer -->

양쪽 다 적는다. 한 방향만 적으면 완화가 영구가 된다.

| 무엇이 관측되면 | 무엇을 하나 |
|---|---|
| 60초로도 insights 실패율이 프로덕션에서 10%를 넘는다 | 값을 더 올리지 않는다. D안(전사 분할)이나 E안(프롬프트)으로 간다. 상한 올리기는 여기서 끝이다 |
| 25초 절단이 걷힌 뒤 insights p95가 20초 아래로 내려온다 | 원인이 일시적이었다는 뜻이다. 이 한 줄을 지우고 기본 25로 되돌린다 |
| 타임아웃 재시도가 성공한 적이 한 번도 없다 | insights에 `retry: 0`을 얹는다(C안). 최악이 60초로 줄고 워치독 무응답 창이 지금보다 짧아진다 |
| 워치독 재요청이 lock에 막혀 사라지는 것이 실제로 관측된다 | 재시도를 줄이거나 lock에 lease를 넣는다. 별도 이슈다 |

## 성공 기준 <!-- designer -->

명령으로 가릴 수 있는 것과 관측으로만 가릴 수 있는 것을 나눈다.

- [ ] 배포되는 `sections.yml`에서 insights만 60초이고 나머지 둘은 25초다 — `uv run pytest tests/unit/infrastructure/config/test_policies.py -m "not eval"`
- [ ] 섹션별 타임아웃이 노드의 `asyncio.timeout`까지 닿는다 — `uv run pytest tests/unit/infrastructure/agent/analysis/test_sections.py -m "not eval"`
- [ ] 섹션 예산을 넘긴 실행이 `TIMEOUT`으로 올라오고 부분 결과가 안 나간다 — `uv run pytest tests/integration/test_analysis_graph.py -m "not eval"`
- [ ] 네 검사가 통과한다 — `harness/current/bin/wf checks`
- [ ] 프로덕션 전사로 분석이 끝까지 돌아 세 섹션이 다 찬다 — **불가**. 실제 회의 전사가 있어야 하고 우리 개발 전사는 중앙값 9.5초라 재현되지 않는다. 배포 뒤 Langfuse에서 `section:insights`의 성공률과 지연 p95를 3일 본다
