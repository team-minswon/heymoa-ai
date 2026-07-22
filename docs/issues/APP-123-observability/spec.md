# 관측성 설계 — 로그와 Langfuse

이슈: APP-123 (부모 APP-98 §2)

## 목적

**각 상태 정의에 대한 트레이싱과 품질 평가.** 장애 조사가 아니다.

지금 분석 파이프라인은 상태가 없고 문맥만으로 도는 일회성 실행이라 관측성 없이도 굴러간다.
이걸 지금 세우는 이유는 이 서버의 핵심이 분석이 아니라 **채팅 agent**이기 때문이다.
거기서는 도구 호출, 승인 후 재개, 임베딩 기반 전사 검색, 대화 memory 저장과 압축이
전부 노드마다 상태를 바꾸며 돈다. 어느 노드가 상태를 어떻게 바꿨는지 못 보면 디버깅도
품질 평가도 불가능하다. **agent보다 먼저 세운다.**

판단이 갈리면 **"채팅 agent에 그대로 얹히는가"**로 자른다. 분석 전용 구조는 두 번 만들게 된다.

## 분업 — 로그는 흐름, Langfuse는 상태

```mermaid
flowchart LR
    A[접수] --> B[큐 대기] --> C[그래프 실행] --> D[완료·실패]
    C -.metadata.-> L[(Langfuse)]

    subgraph 로그
        A
        B
        D
    end
    subgraph Langfuse가 보는 것
        L
    end
```

| | 무엇을 보나 | 왜 |
|---|---|---|
| 로그 | 서비스 흐름 — 접수·큐 대기·완료·실패 | 어느 작업이 언제 들어와서 어떻게 끝났나 |
| Langfuse | 그래프 내부 — 노드 입출력, 토큰, 소요, 도구 호출 | **노드 입출력이 곧 상태 델타다** |

**로그를 노드 안에 넣지 않는다.** agent 루프는 노드가 계속 늘어나는데, 노드마다 로그를 심으면
agent가 커질 때마다 로그 코드를 심어야 하고 그렇게 심은 텍스트로는 상태 전이를 못 본다.

이 분업에서 따라 나오는 결론 하나 — **입출력을 마스킹하지 않는다.**
노드 입출력이 상태 그 자체라서, 가리면 상태 추적이라는 목적이 사라진다.

## 1. 로깅 설정

`create_app()`에서 `logging.basicConfig` 한 줄. 전용 모듈을 만들지 않는다.

```python
logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)-7s %(name)s  %(message)s")
```

```
2026-07-22 21:40:11 INFO    heymoa_ai.application.use_cases.run_analysis  분석을 마쳤습니다: ...
```

형식은 **사람이 읽는 형식**이다. 로그 수집기가 없어서 지금 JSON으로 가면 개발 중 읽기만 나빠진다.
설정에 `log_level: str = "INFO"`를 추가한다.

`dictConfig`로 가지 않는 이유 — **uvicorn과 충돌하지 않는다는 걸 확인했다.**

| 걱정했던 것 | 실제 (`uvicorn.config.LOGGING_CONFIG`) |
|---|---|
| 같은 줄이 두 번 찍힌다 | `uvicorn`·`uvicorn.access`가 `propagate: false`라 root로 안 올라온다 |
| 기존 로거가 죽는다 | `disable_existing_loggers`가 이미 `False`다 |
| root 핸들러가 겹친다 | uvicorn은 root를 안 건드린다 (`root` 키 자체가 없다) |

uvicorn 로그와 우리 로그의 포맷이 달라 보이는 건 남지만 그건 미용이다. 통일하려면
`dictConfig`로 uvicorn 로거를 덮어야 하는데, 이슈가 요구한 것(레벨 조절·우리 포맷)은
한 줄로 이미 충족된다.

## 2. 로그 지점

성공 경로가 통째로 비어 있다. 지금 logger 호출 4곳은 전부 실패 경로다.

| 어디 | 무엇 | 레벨 |
|---|---|---|
| 라우터 | 접수 — `analysis_id`, 세그먼트 수 | INFO |
| `RunAnalysis` 종료 | 소요 시간(초), 결과 3종의 문자 수 | INFO |
| `RunAnalysis` 캐시 적중 | 재분석을 건너뜀 | INFO |

소요는 `time.perf_counter()`로 `RunAnalysis` 안에서 잰다. 기존 실패 로그 4곳은 그대로 둔다.

**시작 로그는 남기지 않는다.** 큐 대기 시간을 보려던 것인데 뺄셈으로 나온다 —
접수와 완료의 시각 차이에서 완료 로그의 분석 소요를 빼면 대기 시간이다.

## 3. Langfuse

처음에 LangSmith로 정했다가 뒤집었다. 이유와 되돌리는 조건은
[관측 도구 ADR](../../decisions/2026-07-22-observability-tool.md)에 있다.
요지는 셋이다 — 키가 403으로 거부됐고, `.env` 경로가 애초에 동작하지 않았고,
전사 원문이 나가는 걸 자체 호스팅으로 피할 길이 LangSmith에는 없다.

값을 치른다. **새 패키지 10개** — `langfuse` + OpenTelemetry 7개 + `protobuf` +
`langchain` 본체(지금까지 `langchain-core`만 썼다).

### 설정은 `Settings`를 거친다

여기가 LangSmith 설계의 구멍이었다. `Settings`는 `.env`를 읽지만 **`os.environ`에는 안 넣는다.**
SDK는 `os.environ`만 보므로, README가 안내한 `.env` 경로로는 한 번도 켜진 적이 없다.
docker compose(`env_file`)나 셸 export로만 동작했다.

그래서 키를 `Settings`로 받아 클라이언트에 **명시적으로 넘긴다.**

```
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_BASE_URL=https://cloud.langfuse.com
LANGFUSE_ENVIRONMENT=development
```

**키가 없으면 꺼진다.** 별도 스위치를 두지 않는다 — 키가 곧 스위치다.
핸들러는 키가 없어도 만들어지지만 비활성으로 떨어지고, 우리는 아예 안 붙인다(경고가 시끄럽다).

### 로그와 trace를 잇는다

실행할 때 도메인 키를 metadata로 실으면 Langfuse에서 그 값으로 찾을 수 있다.

```python
# LangGraphAnalyzer.analyze 안에서
config = {
    "run_name": "analyze-transcript",
    "metadata": {"feature": "analysis", "run_key": run_key, "langfuse_tags": ["analysis"]},
    "callbacks": self._callbacks,
}
await graph.ainvoke(state, config=config)
```

`run_name`은 Langfuse 규칙을 따른다 — **동사가 앞에 오고, 실행마다 바뀌는 값을 넣지 않는다.**
`analyze-transcript-01JABC` 같은 이름은 필터가 안 되고, 그런 값은 metadata로 간다.

**헬퍼 함수로 빼지 않는다.** 지금 부르는 곳이 하나뿐이라 구현 하나짜리 추상이 된다.
채팅이 생겨서 실제로 같은 걸 두 번 쓰게 되면 그때 뽑는다.

대신 **키 이름을 규약으로 못박는다.** 공유해야 하는 건 코드가 아니라 이름이다.

| 키 | 분석 | 채팅 |
|---|---|---|
| `run_name` | `"analyze-transcript"` | `"answer-chat-message"` |
| `feature` | `"analysis"` | `"chat"` |
| `run_key` | `analysis_id` | `chat_id` |
| `langfuse_session_id` | 안 쓴다 | `chat_id` — 여러 턴이 한 대화로 묶인다 |

`analyze`가 `analysis_id`를 받으려면 시그니처가 바뀐다. 지금은 `Transcript`만 받는다 —
port(`TranscriptAnalyzer`)에 인자를 하나 더하는 것까지가 이 이슈 범위다.

### 종료할 때 남은 trace를 밀어낸다

긴 수명 서버는 배치로 보내므로 평소에는 손댈 게 없지만, 컨테이너가 내려갈 때
안 보낸 게 남는다. lifespan의 `finally`에서 `flush()`를 부른다.

### 환경을 나눈다

`LANGFUSE_ENVIRONMENT`로 `development` · `production`을 가른다. 평가 실행은
`LANGFUSE_ENVIRONMENT=eval`로 돌린다 — 평가와 실사용이 섞이면 그때 가서 못 가른다.

품질 평가 자체는 `tests/eval/`의 규칙 기반이 담당한다. Langfuse dataset·evaluator는
채팅 agent가 생길 때 붙인다 — 규칙으로는 대화 품질을 못 잰다.

### 채팅 agent로 갈 때 — 그대로 안 넘어가는 셋

분업 원칙, 키 규약(`run_name`·`feature`·`run_key`), 키가 곧 스위치, flush, 환경 분리는
그대로 얹힌다. 안 넘어가는 것만 적는다.

| 무엇 | 왜 안 넘어가나 | 그때 할 일 |
|---|---|---|
| `output_schema`로 입력 빼기 | 분석은 전사가 상태에 남아서 뺐다. 채팅은 `messages`가 곧 출력이라 뺄 게 없고, 대신 **매 턴 전체 히스토리가 출력에 실린다** | 히스토리 길이를 보고 판단한다. memory 압축이 붙으면 자연히 줄어든다 |
| 한 턴 = 한 trace | **도구 승인 `interrupt`가 실행을 끝낸다.** 승인 후 재개는 새 `ainvoke`라 **새 trace**가 된다. 한 턴이 두 trace로 쪼개진다 | `langfuse_session_id = chat_id`로 묶는다. 세션 매핑이 선택이 아니라 필수가 되는 지점이다 |
| 스트리밍하면 토큰이 사라진다 | OpenAI Chat Completions는 스트리밍일 때 토큰을 기본으로 안 준다. SSE로 흘리는 순간 **토큰 추적이 조용히 죽는다** | `stream_usage=True` — 미리 켜뒀다(`llm.py`) |

그리고 루프는 관측 개수를 늘린다. 분석은 실행당 7개인데 agent 루프는 왕복마다 늘어난다.
무료 티어 한도가 먼저 걸리면 그때 샘플링을 본다.

### 마스킹하지 않는다

Langfuse는 `mask_otel_spans`로 내보내기 직전에 가릴 수 있지만 쓰지 않는다.
**노드 입출력이 곧 상태**라서 가리면 상태 추적이라는 목적이 사라진다.
전사가 나가는 게 문제가 되면 마스킹이 아니라 자체 호스팅으로 간다.

## 4. 테스트

| 무엇 | 어떻게 | 계층 |
|---|---|---|
| 레벨이 설정대로 먹는가 | `caplog` | unit |
| 완료 로그에 소요 시간이 남는가 | `caplog` | unit |
| metadata에 `feature`·`run_key`가 실리는가 | 가짜 모델로 config 확인 | integration |

Langfuse에 실제로 나가는지는 테스트하지 않는다. 네트워크가 걸리고,
키가 없을 때 안 나가는 것은 우리가 콜백을 안 붙이는 것으로 이미 정해진다.

## 만들지 않는 것

| 무엇 | 왜 | 되돌리는 조건 |
|---|---|---|
| `X-Request-Id` 전파 | 값을 하려면 server가 헤더를 보내거나, 로그 수집기가 있거나, 인스턴스가 여럿이어야 하는데 셋 다 아니다. 지금 넣으면 우리가 만든 id를 우리 로그에만 찍고 끝인데 그건 `analysis_id`가 이미 하는 일이다. 게다가 202로 끊는 구조라 `ContextVar`가 큐를 못 건너가서 DTO나 큐 시그니처를 손대야 한다 | server가 `X-Request-Id`를 보내기 시작하거나 인스턴스가 둘 이상이 될 때 |
| JSON 로그 | 수집기가 없다. 지금 바꾸면 개발 중 읽기만 나빠진다 | 로그 수집기를 붙일 때 |
| OpenTelemetry · 메트릭 | 수집기도 대시보드도 없다. 아무 데도 안 보내는 계측만 남는다 | 배포 후 실제 부하를 보게 될 때 |
| 토큰 비용 집계 | Langfuse가 이미 보여준다 | 써보고 부족하면 |
| Langfuse dataset·evaluator | 지금 평가 대상은 markdown 3종이고 규칙으로 잡힌다 | 채팅 agent가 생길 때 |
| 전용 로깅 모듈 · `dictConfig` | uvicorn과 충돌하지 않는 걸 확인했다. `basicConfig` 한 줄로 끝난다 | uvicorn 로그까지 포맷을 통일해야 할 때 |
| `run_config()` 헬퍼 | 호출자가 하나다. 구현 하나짜리 추상 | 채팅이 같은 dict를 두 번째로 쓸 때 |
| 분석 시작 로그 | 접수·완료 시각과 분석 소요에서 큐 대기가 뺄셈으로 나온다 | 큐가 실제로 밀려서 대기 시간을 직접 봐야 할 때 |

## 성공 기준

- [ ] 분석 하나가 접수·완료(또는 실패)될 때 로그가 남고 `analysis_id`로 이어진다
- [ ] 완료 로그의 분석 소요로 큐 대기 시간을 계산할 수 있다
- [ ] 로그 레벨을 설정으로 바꿀 수 있다
- [ ] Langfuse 키를 넣으면 노드별 소요·토큰이 보이고 `run_key`로 찾을 수 있다. 키가 없으면 아무것도 안 나간다
- [ ] trace를 실제로 받아서 Langfuse 베스트 프랙티스와 대조했다 (이름·중첩·관측 타입·입출력)
