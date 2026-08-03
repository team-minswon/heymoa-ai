# insights 섹션 25초 타임아웃으로 인한 프로덕션 분석 전량 실패 — 구현 계획

## 순서 <!-- designer -->

```mermaid
flowchart LR
    T1[1 insights 예산 60초<br/>+ 주석 정정] --> T2[2 배포 yml 값 고정]
    T1 --> T3[3 섹션별 예산이<br/>노드까지 닿는지 고정]
```

1을 먼저 하는 이유는 2가 그 값을 단언하기 때문이다. 2와 3은 서로 안 기댄다. 3은 1이 없어도
쓸 수 있지만 같은 PR에서 나가는 편이 리뷰가 짧다.

## 태스크 <!-- designer -->

### 1. insights 섹션 예산 60초

- **고칠 것**: `src/heymoa/infrastructure/config/sections.yml`
- **무엇을**: `insights` 블록에 `timeout_seconds: 60` 한 줄을 더한다. `limits`는 안 건드린다.
  파일 머리 주석의 "분석은 15~30초 안에 끝나야 해서"를 지금 값과 맞춘다 — 섹션 하나가 예외를
  갖고 있고 왜 그런지, 언제 되돌리는지를 spec으로 링크한다. 값을 옮겨 적지 않는다
- **덮는 케이스**: spec 「테스트 케이스」의 1
- **검증**: `uv run python -c "from heymoa.infrastructure.config.policies import load_analysis_policy as l; p=l(); print({s.key: p.limits_for(s).timeout_seconds for s in p.sections})"` 를 돌려서 insights만 60.0이 나오면 통과입니다

### 2. 배포되는 정책 값 고정

- **고칠 것**: `tests/unit/infrastructure/config/test_policies.py`
- **무엇을**: 배포되는 `sections.yml`을 로드해 섹션마다 실효 예산을 단언한다. 값을 테스트 안에
  다시 적지 말고 `limits_for`로 계산한 것을 본다. insights가 60, 나머지 둘이 25다.
  이 파일이 이미 "패키지에 담긴 yml이 지금 코드로 파싱되는가"를 보는 자리다
- **덮는 케이스**: spec 「테스트 케이스」의 1
- **검증**: `uv run pytest tests/unit/infrastructure/config/test_policies.py -m "not eval"` 이 전부 통과하고, `sections.yml`의 60을 25로 되돌리면 그 테스트만 빨개지면 통과입니다

### 3. 섹션별 예산이 노드까지 닿는지 고정

- **고칠 것**: `tests/unit/infrastructure/agent/analysis/test_sections.py`
- **무엇을**: 지금 이 파일은 섹션별 **재시도**만 고정한다. 섹션별 **타임아웃**을 같은 방식으로
  고정한다. `_policy`가 섹션마다 `timeout_seconds`도 받게 넓히고, 한 섹션에만 아주 짧은
  예산(0.05초)을 주고 모델이 그보다 오래 걸리게 해서 **그 섹션만** 잘리는 것을 본다.
  나머지 섹션은 자기 결과를 채운다. 실제 60초를 기다리지 않는다.
  기본값 상속(케이스 2)과 0 이하 거절(케이스 5)은 `tests/unit/application/analysis/test_sections_policy.py`에
  이미 있으므로 다시 쓰지 않는다. 케이스 4는 `tests/integration/test_analysis_graph.py`가
  이미 `TIMEOUT`까지 확인한다 — 섹션별 값으로 잘려도 같은 경로인지만 확인하고, 같으면 안 더한다
- **덮는 케이스**: spec 「테스트 케이스」의 3, 4, 5 (2는 기존 테스트가 덮는 것을 확인만)
- **검증**: `uv run pytest tests/unit/infrastructure/agent/analysis/test_sections.py tests/unit/application/analysis/test_sections_policy.py -m "not eval"` 이 통과하고, `section.py`의 `asyncio.timeout(limits.timeout_seconds)`를 `limits`가 아닌 고정값으로 바꾸면 새 테스트가 빨개지면 통과입니다

## 반박에 대한 답 <!-- designer -->

| 반박 | 어떻게 했나 |
|---|---|
| 1. 60의 근거가 지금 코드의 것이 아니고 원인도 안 밝혀졌다 | 절반 받았다. 「확인 못 한 것」에 참 분포와 "왜 insights만 느린가"를 둘 다 적었다. 다만 **지금 코드로는 그 분포를 잴 수 없다** — 25초 절단이 관측치를 자르고 있어서다. Langfuse 조회도 자격 증명이 막혀 못 했다. 그래서 이 한 줄을 "관측을 여는 조치"로 규정하고, 「되돌리는 조건」에 실패율 10%·p95 20초 두 문턱과 D안·E안으로 가는 길을 적었다. 상한 올리기는 여기서 끝이다 |
| 2. 재시도를 두면 최악 121초. 그동안 lock에 막혀 워치독 재요청이 사라진다 | 안 고쳤다. `retry: 0`은 C안으로 표에 적고 안 골랐다. 섹션 재시도가 provider 429를 먹는 유일한 장치라고 활성 ADR(`docs/decisions/2026-07-31-no-analysis-concurrency-cap.md`)이 상한을 안 두는 근거로 명시한다. 타임아웃 재시도의 성공률을 모르는 채 없애면 그 전제를 조용히 깬다. 121초는 **실패하는 실행만** 길어지는 것이고, 「되돌리는 조건」에 "타임아웃 재시도가 한 번도 성공한 적 없으면 `retry: 0`"을 넣었다 |
| 3. 사용자가 아무것도 못 받는 진짜 이유는 부분 성공 금지다 | 받았다. 「하지 않는 것」에 F안으로 명시하고 왜 이번에 안 하는지(계약에 부분 상태가 없다) 적었다. 성공 기준에서도 "사용자가 결과를 받는다"를 명령으로 판정하지 않고 **불가**로 갈라 관측 항목으로 내렸다 |
| 4. APP-298의 "15~30초 예산"과 "긴 전사 분할"이 살아 있는데 앞의 것만 조용히 폐기한다 | 받았다. 분할 요약을 D안으로 표에 넣고 왜 지금 안 고르는지 적었다(원인이 길이인지 프롬프트인지 못 갈랐다). `sections.yml` 주석 정정을 태스크 1에 넣었다. APP-298 이슈 폴더 문서는 굳은 기록이라 안 고친다. 예산 자체를 다시 세우는 것은 「하지 않는 것」에 후속으로 뺐다 |
| 5. 바깥 마감은 HTTP·ALB가 아니라 배포 SIGTERM과 워치독이다 | 받았다. 「확인 못 한 것」에 워치독 주기와 SIGTERM을 적고, HTTP·ALB·ASGI는 "닫힌 것"으로 한 줄 적어 다음 사람이 다시 안 파게 했다 |
| 6. 성공 기준을 판정할 명령이 없다. 제안된 테스트는 배선을 본다 | 받았다. 성공 기준을 명령으로 되는 넷과 **불가** 하나로 갈랐다. 배선 테스트가 판정하는 것은 "yml 한 줄이 노드까지 닿는다"까지라고 spec에 적었고, 프로덕션 회복은 3일 관측으로 뒀다. 태스크 2·3의 검증에는 "무엇을 되돌리면 빨개지는가"를 붙였다 |
| 7. 되돌리는 조건이 한 방향만 있으면 60이 영구가 된다 | 받았다. 「되돌리는 조건」을 네 줄로 쓰고 완화 방향과 원복 방향을 둘 다 넣었다 |
| 8. spec.md가 아직 템플릿 그대로다 | 받았다. 이 세션에서 채웠다. 위 1~7은 채운 spec 위에서 다시 대조한 것이다 |
