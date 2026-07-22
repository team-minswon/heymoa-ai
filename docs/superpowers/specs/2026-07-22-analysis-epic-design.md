# 전사 분석 기능 설계

**상태**: 승인됨 · 2026-07-22
**이슈**: [APP-96](https://linear.app/minswon/issue/APP-96)
**계약**: [`contracts/heymoa-ai.openapi.yml`](https://github.com/team-minswon/docs/blob/main/contracts/heymoa-ai.openapi.yml) — `POST /internal/v1/analyses`

회의 전사 전체를 받아 개요·할 일·인사이트를 만들고 heymoa-server로 돌려준다.
요청은 즉시 202로 끊고 결과는 callback으로 보낸다.

> **계약은 `origin/main`에서 읽는다.** 로컬 `../docs`는 작업 브랜치에 있을 수 있다.
> 이 설계도 한 번 낡은 브랜치의 스키마를 보고 쓰였다가 고쳤다 —
> `git -C ../docs show origin/main:contracts/heymoa-ai.openapi.yml`

**결과 3종은 전부 markdown 문자열이다.** 오브젝트 배열이 아니다(`840acee`에서 바뀌었다).
server는 파싱 없이 그대로 저장하고 web이 markdown으로 렌더한다. 그래서 우리도 structured
output을 쓰지 않는다 — 모델이 뱉은 markdown이 그대로 payload가 된다.
형식 규칙은 프롬프트가 갖는다.

## 1. 실행 구조 — 큐를 port 뒤에 둔다

202를 먼저 반환해야 하므로 분석은 요청 처리와 분리된다. 지금은 프로세스 안에서 돌리지만
언젠가 별도 워커로 나간다. 그날 바뀌는 범위를 DI 한 줄로 묶어두는 게 이 절의 목적이다.

```python
# application/ports/queue.py
class AnalysisQueue(Protocol):
    """받았다는 것만 보장한다. 언제 처리되는지는 약속하지 않는다."""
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

### 처리 중이던 요청이 사라지는 걸 감수하는 근거

프로세스가 죽으면 처리 중이던 분석이 사라진다. 그 구멍은 이미 메워져 있다 —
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

`AnalysisResult`는 필드 셋이 전부 `str`이다. 없으면 빈 문자열이지 빈 배열이 아니다.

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

| port | 어디 | 시그니처 | 구현 |
|---|---|---|---|
| `AnalysisQueue` | `application/ports/` | `enqueue(job)` | `InProcessQueue` |
| `TranscriptAnalyzer` | `domain/ports/` | `analyze(Transcript) -> AnalysisResult` | `LangGraphAnalyzer` |
| `AnalysisResultStore` | `domain/ports/` | `get(id)` / `save(id, result)` | `PgResultStore` |
| `AnalysisNotifier` | `domain/ports/` | `succeeded(...)` / `failed(...)` | `HttpNotifier` |

**`AnalysisQueue`만 `application/ports/`에 있다.** `AnalysisJob`(application DTO)을 받으므로
domain에 두면 domain이 application을 import하게 되어 의존 방향이 뒤집힌다.
나머지 셋은 domain 엔티티와 원시 타입만 다뤄서 domain에 남는다.

```python
class RunAnalysis:
    def __init__(self, analyzer, results, notifier) -> None: ...

    async def __call__(self, job: AnalysisJob) -> None:
        if cached := await self.results.get(job.analysis_id):
            await self.notifier.succeeded(...)    # 전에 끝낸 것 → 결과만 다시 보낸다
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

**반대로 뒤집을 조건**: 항목을 한 번의 호출로 다 뽑게 되면 노드가 하나뿐이라 그래프가 무의미해진다.

## 4-1. 멱등성은 두 층이다

계약이 "진행 중이든 완료됐든 새 작업을 만들지 않는다"고 정했다. 층이 다르다.

| 언제 | 무엇이 막나 | 결과 |
|---|---|---|
| 진행 중 재요청 | `InProcessQueue._inflight` | 202만. 보낼 결과가 아직 없다 |
| 완료 후 재요청 | `AnalysisResultStore` 캐시 | 202 + 보관된 결과를 callback으로 재발송 |

**완료 캐시만으로는 부족하다.** 소비자가 둘이면 같은 `analysisId`를 각각 꺼내 둘 다
캐시 미스를 보고 LLM을 두 번 돌린다. 큐 단계에서 걸러야 한다.

`ponytail:` 단일 프로세스 가정이다. 인스턴스가 늘면 DB advisory lock으로 올린다.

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

`langchain-openai`의 `ChatOpenAI` 하나가 OpenAI와 vLLM을 둘 다 커버한다. **vLLM은 어댑터를 따로 만들지 않는다.**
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

## 7. 이슈

[APP-96](https://linear.app/minswon/issue/APP-96) 하나다. 기능 단위로 자르면 "전사를 요약한다"
뿐이고, 멱등성도 그 기능이 안전하게 돌기 위한 조건이지 별개 기능이 아니다.

앞서 검토한 "골격(스텁) → 그래프 → 멱등성" 분할은 구현 순서지 이슈가 아니라서
PR 안의 커밋으로 간다.

## 기각한 대안

- **FastAPI BackgroundTasks 직접 사용** — port 뒤에 감싸는 순간 request 스코프에 묶인 게 오히려
  DI를 어색하게 만든다. 앱 수명에 붙은 큐가 shutdown 처리도 명확하다
- **별도 워커(arq/celery)를 지금 도입** — server가 이미 재시도·워치독을 소유한다. 기능 중복
- **항목 셋을 한 번에 뽑기** — 입력 토큰은 1배지만 프롬프트가 커져 품질이 흔들리고,
  항목별 평가와 부분 재시도가 불가능해진다. prompt caching이 토큰 3배 문제를 대부분 지운다
- **분석에도 checkpointer** — 저장할 상태가 없다
- **`TextGenerator` 저수준 port** — application이 프롬프트를 알게 된다
