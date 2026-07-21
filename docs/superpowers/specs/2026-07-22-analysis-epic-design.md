# 전사 분석 기능 설계

**상태**: 승인됨 · 2026-07-22
**계약**: [`../docs/contracts/heymoa-ai.openapi.yml`](../../../../docs/contracts/heymoa-ai.openapi.yml) — `POST /internal/v1/analyses`

회의 전사 전체를 받아 개요·할 일·인사이트를 만들고 heymoa-server로 돌려준다.
요청은 즉시 202로 끊고 결과는 callback으로 보낸다.

## 1. 실행 구조 — 큐를 port 뒤에 둔다

202를 먼저 반환해야 하므로 분석은 요청 처리와 분리된다. 지금은 프로세스 안에서 돌리지만
언젠가 별도 워커로 나간다. 그날 바뀌는 범위를 DI 한 줄로 묶어두는 게 이 절의 목적이다.

```python
# domain/ports/analysis.py
class AnalysisQueue(Protocol):
    """접수만 보장한다. 실행 시점은 구현이 정한다."""
    async def enqueue(self, job: AnalysisJob) -> None: ...
```

**port는 함수가 아니라 데이터를 받는다.** 클로저를 받으면 직렬화가 안 돼서 다른 프로세스로
못 보낸다. arq로 갈아끼우는 날 port까지 다시 짜게 된다.

`enqueue`가 `async`인 것도 같은 이유다. in-process 구현은 즉시 반환하지만 Redis 구현은
네트워크를 탄다. 지금 동기로 만들면 그날 use case와 테스트가 전부 바뀐다.

**타이밍을 약속하지 않는다.** "반환 시점에 실행이 시작됐다"를 보장하면 워커 구현이 그걸 못 지킨다.

| 구현 | 무엇 | 언제 |
|---|---|---|
| `InProcessQueue` | `asyncio.Queue` + 소비자 태스크 N개 | 지금 |
| `ArqQueue` | 같은 payload를 Redis로 | 유실이 관측되면 |

`asyncio.Queue`를 쓰는 이유는 세마포어보다 arq와 모양이 같아서다. 갈아끼울 때 바뀌는 건
"큐가 프로세스 안에 있나 Redis에 있나"뿐이다. 소비자 개수가 곧 동시 실행 상한이라
세마포어가 따로 필요 없다.

**큐는 use case를 모른다.** 소비자에게 핸들러를 주입한다.

```python
class InProcessQueue:
    def __init__(self, handler: Callable[[AnalysisJob], Awaitable[None]], workers: int = 2): ...
```

### 잡 유실을 감수하는 근거

프로세스가 죽으면 진행 중인 분석이 사라진다. 그 구멍은 이미 메워져 있다 —
**재시도와 워치독이 heymoa-server 소유다.** server가 타임아웃을 보고 재요청하면
멱등성 캐시가 중복 실행을 막는다. 여기서 워커를 넣으면 server가 하는 일을 한 번 더 하는 셈이다.

## 2. 레이어와 DTO

```
presentation/schemas/     CreateAnalysisRequest      계약 wire 포맷. camelCase, extra=forbid
        ↓ 라우터가 변환
application/dto/          AnalysisJob                queue payload. snake_case, 직렬화 가능
        ↓ use case가 변환
domain/entities/          Transcript, AnalysisResult 순수 dataclass. 외부 의존 0
```

**domain만 dataclass, application DTO는 pydantic.** queue payload는 직렬화가 요구사항이다.
dataclass로 시작하면 워커 전환 때 직렬화 코드를 새로 짜게 된다. pydantic은 프레임워크가 아니라
데이터 라이브러리라 "프레임워크를 갈아엎어도 안쪽이 안 바뀐다"는 계약의 취지에 안 걸린다.

### callback 스키마는 presentation에 못 둔다

레이어 방향이 막는다. callback을 보내는 건 infrastructure인데 infrastructure는 presentation을
import할 수 없다.

| 방향 | 어디 |
|---|---|
| inbound — server가 우리를 부름 | `presentation/schemas/` |
| outbound — 우리가 server를 부름 | `infrastructure/heymoa_server/schemas.py` |

## 3. port 4개

| port | 시그니처 | 구현 |
|---|---|---|
| `AnalysisQueue` | `enqueue(job)` | `InProcessQueue` |
| `TranscriptAnalyzer` | `analyze(Transcript) -> AnalysisResult` | `LangGraphAnalyzer` |
| `AnalysisResultStore` | `get(id)` / `save(id, result)` | `PgResultStore` |
| `AnalysisNotifier` | `send(callback)` | `HttpNotifier` |

```python
class RunAnalysis:
    def __init__(self, analyzer, results, notifier) -> None: ...

    async def __call__(self, job: AnalysisJob) -> None:
        if cached := await self.results.get(job.analysis_id):
            await self.notifier.send(cached)      # 완료된 잡 → 재발송
            return
        try:
            result = await self.analyzer.analyze(job.to_transcript())
        except Exception as e:
            await self.notifier.send(failed(job.analysis_id, e))
            return
        await self.results.save(job.analysis_id, result)
        await self.notifier.send(succeeded(job.analysis_id, result))
```

SRP의 실제 이득은 클래스가 작아지는 게 아니라 **테스트가 HTTP·DB·LLM 없이 돈다**는 것이다.

### port를 쓰는 쪽이 정의한다

`LLMClient` 하나에 `generate`와 `stream`을 몰아넣으면 분석 테스트가 스트리밍 스텁까지
만들어야 한다. 바뀌는 이유가 다르고 쓰는 쪽도 다르다. 나누는 건 구현이 아니라 소비자의 시야다.

`TranscriptAnalyzer`가 `TextGenerator`보다 나은 것도 같은 이유다. 저수준 port를 두면
application이 프롬프트 3개를 알게 된다.

## 4. 분석 그래프 — LangGraph fan-out

세 요약은 서로 의존하지 않는다. 순차로 돌 이유가 없다.

```mermaid
flowchart LR
    T[transcript] --> O[개요]
    T --> A[할 일]
    T --> I[인사이트]
    O --> R[AnalysisResult]
    A --> R
    I --> R
```

노드가 서로 다른 state 키를 쓰므로 reducer가 필요 없다. 같은 super-step에서 동시에 돌고
셋 다 끝나야 다음으로 넘어간다.

**checkpointer를 달지 않는다.** 일회성 실행이라 저장할 상태가 없다.
`langgraph-checkpoint-postgres`는 채팅 그래프의 의존성이지 여기 것이 아니다.

각 노드는 `RetryPolicy(max_attempts=3, backoff_factor=2.0, jitter=True)`와 `timeout`을 갖는다.
셋 중 하나만 rate limit에 걸렸을 때 그 노드만 다시 돈다.

부분 실패는 노드 재시도가 먼저 흡수하고, 그래도 실패하면 그래프 전체가 예외로 끝난다.
계약상 셋 다 required라 **부분 성공이라는 상태가 없다.**

### 왜 LangGraph인가 — 한 번 뒤집힌 결정

순차 3회 호출일 때는 LangGraph가 줄 게 없었다. 노드 3개짜리 직선 그래프는
`await gen(p1); await gen(p2); await gen(p3)`보다 나은 게 없고, 테스트에 그래프를 띄워야 하는
비용만 는다.

병렬 fan-out이 확정되면서 값이 생겼다. fan-out/fan-in과 노드별 재시도가 LangGraph의 기본 기능이다.

**반대로 뒤집을 조건**: 병렬을 접고 단일 호출 + structured output으로 가면 그래프가 다시 무의미해진다.

## 5. LLM provider — 캐시 경계를 데이터로 표현한다

provider 셋의 차이는 하나뿐이다. **캐시 경계를 명시해야 하는가.**

| provider | 캐싱 | 코드 영향 |
|---|---|---|
| OpenAI | 1024토큰 접두 자동 | 없음 |
| vLLM | 서버측 automatic prefix caching | 없음 — OpenAI 호환 API라 `base_url`만 다름 |
| Bedrock | `{"cachePoint": {"type": "default"}}` 직접 삽입 | 있음 |

```python
@dataclass(frozen=True)
class CachedPrompt:
    prefix: str        # transcript — 세 요약이 공유하는 구간
    instruction: str   # 항목별 지시
```

문자열 하나로 넘기면 어디까지가 재사용 구간인지 어댑터가 알 수 없다.

**OpenAI 캐싱에는 순서 제약이 딸린다.** transcript를 앞에, 지시를 뒤에 둬야 접두가 공유된다.
반대로 짜면 캐시가 한 번도 안 먹는다.

### 지금 넣는 범위

`langchain-openai`의 `ChatOpenAI` 하나가 OpenAI와 vLLM을 둘 다 커버한다. **vLLM은 어댑터가 0개다.**
Bedrock 어댑터는 실제로 갈 때 붙이고, 경계(`CachedPrompt` + 어댑터 Protocol)만 지금 긋는다.

```
LLM_PROVIDER=openai | vllm | bedrock
LLM_BASE_URL=        # vLLM일 때만
LLM_MODEL=
```

**Bedrock 전환 시 알려진 함정**: LangChain 계층이 `cachePoint` 블록을 벗겨내는 문제가
보고돼 있다([deepagents#917](https://github.com/langchain-ai/deepagents/issues/917)).
캐시가 안 먹으면 여기부터 의심하고, boto3 Converse API 직접 호출을 검토한다.
Bedrock 캐싱은 Claude·Nova 계열만 지원한다.

## 6. 동시성 상한

소비자 N개 × 분석당 3 동시 호출 = **동시 LLM 요청 3N개**다. 소비자 기본값을 2로 잡아
6개에서 시작하고, provider rate limit을 보고 조정한다. 소비자 개수는 설정값이다.

## 7. 이슈 분할

기능 단위로 자르면 둘이다. 앞서 검토한 "골격(스텁) → 그래프" 분할은 구현 순서지 기능이 아니라서
이슈가 아니라 PR 안의 커밋으로 간다.

| 이슈 | 상태 | 무엇 |
|---|---|---|
| 회의 전사에서 개요·할 일·인사이트를 자동으로 만든다 | `Todo` | 요청 접수 → 그래프 실행 → callback |
| 같은 분석 요청이 여러 번 와도 한 번만 처리한다 | `Backlog` | 결과 보관 + 재발송 |

본문 초안은 [부록](#부록--linear-이슈-본문-초안)에 있다.

## 기각한 대안

- **FastAPI BackgroundTasks 직접 사용** — port 뒤에 감싸는 순간 request 스코프에 묶인 게 오히려
  DI를 어색하게 만든다. 앱 수명에 붙은 큐가 shutdown 처리도 명확하다
- **별도 워커(arq/celery)를 지금 도입** — server가 이미 재시도·워치독을 소유한다. 기능 중복
- **단일 호출 + structured output** — 입력 토큰은 1배지만 프롬프트가 커져 품질이 흔들리고,
  항목별 평가와 부분 재시도가 불가능해진다. prompt caching이 토큰 3배 문제를 대부분 지운다
- **분석에도 checkpointer** — 저장할 상태가 없다
- **`TextGenerator` 저수준 port** — application이 프롬프트를 알게 된다

---

## 부록 — Linear 이슈 본문 초안

형식은 [`../docs/pm/linear/README.md`](../../../../docs/pm/linear/README.md)의 최소 형식을 따른다.
라벨은 `heymoa-ai` + `Feature`.

### 이슈 1 (상위) — 회의 전사에서 개요·할 일·인사이트를 자동으로 만든다

~~~markdown
## 배경과 근거
- 결정·문제: 회의가 끝나면 사람이 전사를 다시 읽어야 요점을 안다. 이걸 자동으로 만든다.
- 관련 docs·계약: docs/contracts/heymoa-ai.openapi.yml (POST /internal/v1/analyses)
- 설계: heymoa-agent/docs/superpowers/specs/2026-07-22-analysis-epic-design.md

## 목표와 범위

전사가 끝나면 heymoa-server가 우리에게 전문을 보낸다. 우리는 즉시 "접수했다"고 답하고,
뒤에서 세 가지를 만들어 다 되면 server로 돌려준다.

| 무엇 | 예 |
|---|---|
| 개요 | 이번 회의가 무엇에 대한 것이었는지 |
| 할 일 | "민수가 배포 스크립트 수정" 같은 실행 항목 |
| 인사이트 | 회의에서 드러난 문제나 결정 |

분석은 최대 몇 분이 걸린다. 그래서 요청을 붙잡아두지 않고 바로 끊은 뒤,
끝나면 다시 연락하는 방식이다.

```mermaid
sequenceDiagram
    participant S as heymoa-server
    participant A as heymoa-ai
    participant L as LLM

    S->>A: 전사 전체를 보낸다
    A-->>S: 접수했다 (202)
    Note over A: 요청은 여기서 끝난다

    par 동시에 세 가지
        A->>L: 개요를 뽑아줘
        A->>L: 할 일을 뽑아줘
        A->>L: 인사이트를 뽑아줘
    end

    A->>S: 결과 전달 (callback)
```

세 가지는 서로 상관없어서 동시에 만든다. 순서대로 하면 3배 오래 걸린다.
하나가 일시적으로 실패하면 그것만 다시 시도하고, 그래도 안 되면 실패로 알린다.

- 포함: 요청 접수와 검증 · 202 응답 · 분석 실행 · 결과 callback · 실패 callback
- 제외: 같은 요청이 두 번 왔을 때의 처리 (하위 이슈) · 채팅 기능 · 결과 보관

## 완료 조건
- [ ] 전사를 보내면 202가 즉시 돌아온다 (분석을 기다리지 않는다)
- [ ] 잠시 뒤 callback으로 개요·할 일·인사이트 세 가지가 도착한다
- [ ] 세 가지가 동시에 만들어진다 (순차 대비 시간이 줄어드는 것이 확인된다)
- [ ] LLM이 실패하면 실패 callback이 도착하고, 스트림이 조용히 멈추지 않는다
- [ ] 계약(openapi)에 없는 필드가 요청·응답에 없다
- [ ] uv run pytest / ruff / mypy / lint-imports 전부 통과

## 실행 정보
- 담당자: 이민형
- 기한: 미정 — 프로젝트 목표일(2026-07-27) 확정 후 배정
- 대상 repo: heymoa-agent

## 구현·검증 근거
- PR·commit: (구현 후 기록)
```

### 이슈 2 (하위) — 같은 분석 요청이 여러 번 와도 한 번만 처리한다

~~~markdown
## 배경과 근거
- 결정·문제: heymoa-server는 응답이 늦으면 같은 분석을 다시 요청한다. 그대로 두면
  같은 회의를 두 번 분석해 LLM 비용이 두 배로 나가고, 결과도 매번 달라진다.
- 관련 docs·계약: docs/contracts/heymoa-ai.openapi.yml — "같은 analysisId 재요청 시
  진행 중이든 완료됐든 동일하게 202를 반환한다. 이미 완료된 잡이면 callback을 재발송한다."
- 상위 이슈: 회의 전사에서 개요·할 일·인사이트를 자동으로 만든다

## 목표와 범위

분석 요청에는 서버가 발급한 고유 번호가 붙어 있다. 같은 번호가 다시 오면
새로 분석하지 않는다.

```mermaid
flowchart TD
    R[같은 번호로 요청이 또 왔다] --> Q{전에 끝낸 적 있나}
    Q -->|있다| S[보관된 결과를 다시 보낸다]
    Q -->|없다| N[정상적으로 분석한다]
```

이게 없으면 서버의 재시도가 그대로 중복 분석이 된다. 서버 쪽 재시도를 막는 게 아니라,
우리가 안전하게 받아내는 쪽이다.

- 포함: 결과 보관 · 중복 요청 판별 · 완료된 요청의 결과 재발송
- 제외: 보관 기간 정책 · 결과 조회 API (요청이 없다)

## 완료 조건
- [ ] 같은 번호로 두 번 요청해도 LLM 호출은 한 번만 일어난다
- [ ] 두 번째 요청에도 202가 돌아오고, 보관된 결과가 callback으로 다시 간다
- [ ] 다른 번호면 정상적으로 새 분석이 돈다
- [ ] uv run pytest / ruff / mypy / lint-imports 전부 통과

## 실행 정보
- 담당자: 이민형
- 기한: 미정
- 대상 repo: heymoa-agent

## 구현·검증 근거
- PR·commit: (구현 후 기록)
```
