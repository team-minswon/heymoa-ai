# 관측성 설계 — 로그와 LangSmith

이슈: APP-123 (부모 APP-98 §2)

## 목적

**각 상태 정의에 대한 트레이싱과 품질 평가.** 장애 조사가 아니다.

지금 분석 파이프라인은 상태가 없고 문맥만으로 도는 일회성 실행이라 관측성 없이도 굴러간다.
이걸 지금 세우는 이유는 이 서버의 핵심이 분석이 아니라 **채팅 agent**이기 때문이다.
거기서는 도구 호출, 승인 후 재개, 임베딩 기반 전사 검색, 대화 memory 저장과 압축이
전부 노드마다 상태를 바꾸며 돈다. 어느 노드가 상태를 어떻게 바꿨는지 못 보면 디버깅도
품질 평가도 불가능하다. **agent보다 먼저 세운다.**

판단이 갈리면 **"채팅 agent에 그대로 얹히는가"**로 자른다. 분석 전용 구조는 두 번 만들게 된다.

## 분업 — 로그는 흐름, LangSmith는 상태

```mermaid
flowchart LR
    A[접수] --> B[큐 대기] --> C[그래프 실행] --> D[완료·실패]
    C -.metadata.-> L[(LangSmith)]

    subgraph 로그
        A
        B
        D
    end
    subgraph LangSmith가 보는 것
        L
    end
```

| | 무엇을 보나 | 왜 |
|---|---|---|
| 로그 | 서비스 흐름 — 접수·큐 대기·완료·실패 | 어느 작업이 언제 들어와서 어떻게 끝났나 |
| LangSmith | 그래프 내부 — 노드 입출력, 토큰, 소요, 도구 호출 | **노드 입출력이 곧 상태 델타다** |

**로그를 노드 안에 넣지 않는다.** agent 루프는 노드가 계속 늘어나는데, 노드마다 로그를 심으면
agent가 커질 때마다 로그 코드를 심어야 하고 그렇게 심은 텍스트로는 상태 전이를 못 본다.

이 분업에서 따라 나오는 결론 하나 — **`LANGSMITH_HIDE_INPUTS`를 쓰지 않는다.**
노드 입출력이 상태 그 자체라서, 가리면 상태 추적이라는 목적이 사라진다.

## 1. 로깅 설정

`infrastructure/logging.py`의 `configure_logging(settings)` 하나. `dictConfig` 한 번.
`create_app()`에서 부른다.

```
2026-07-22 21:40:11 INFO    heymoa_ai.application.use_cases.run_analysis  분석을 마쳤습니다: ...
```

형식은 **사람이 읽는 형식**이다. 로그 수집기가 없어서 지금 JSON으로 가면 개발 중 읽기만 나빠진다.

함정 둘을 피한다.

| 함정 | 대응 |
|---|---|
| uvicorn이 자기 로거에 핸들러를 직접 붙여 같은 줄이 두 번 찍힌다 | `uvicorn`·`uvicorn.access`의 핸들러를 비우고 `propagate: True`로 root에 넘긴다 |
| `disable_existing_loggers` 기본값이 `True`라 이미 만들어진 로거가 죽는다 | 명시적으로 `False` |

설정에 `log_level: str = "INFO"`를 추가한다.

## 2. 로그 지점

성공 경로가 통째로 비어 있다. 지금 logger 호출 4곳은 전부 실패 경로다.

| 어디 | 무엇 | 레벨 |
|---|---|---|
| 라우터 | 접수 — `analysis_id`, 세그먼트 수 | INFO |
| `RunAnalysis` 진입 | 분석 시작 | INFO |
| `RunAnalysis` 종료 | 소요 시간(초), 결과 3종의 문자 수 | INFO |
| `RunAnalysis` 캐시 적중 | 재분석을 건너뜀 | INFO |

접수와 시작을 따로 남기는 이유는 **그 사이가 큐 대기 시간**이기 때문이다. 한 줄로 합치면
큐가 밀리는지 분석이 느린지 구분이 안 된다. 소요는 `time.perf_counter()`로 `RunAnalysis`
안에서 잰다. 기존 실패 로그 4곳은 그대로 둔다.

## 3. LangSmith

`langsmith`는 `langchain-core` 의존으로 **이미 설치돼 있다**(0.10.9). 새 의존성이 없고,
LangChain이 자동 계측하므로 켜는 것은 환경변수뿐이다. 코드에 `if tracing:` 분기를 넣지 않는다.

```
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=...
LANGSMITH_PROJECT=heymoa-ai-local
```

`Settings`에 넣지 않는다. langsmith SDK가 환경변수를 직접 읽으므로 우리가 또 들고 있으면
관리 지점이 둘이 된다. **기본은 꺼짐** — 전사 원문과 요약이 외부로 나가므로, 운영 도입은
개인정보 판단이 끝난 뒤에 한다.

### 로그와 trace를 잇는다

코드가 필요한 곳은 여기 하나다. 실행할 때 도메인 키를 metadata로 실으면 LangSmith에서
그 값으로 찾을 수 있다. 없으면 trace 목록이 익명 실행 더미가 된다.

```python
# infrastructure/tracing.py
def run_config(*, feature: str, key: str) -> RunnableConfig:
    return {"metadata": {"feature": feature, "run_key": key}}
```

부르는 곳은 `LangGraphAnalyzer.analyze`이고, 만든 config를 `graph.ainvoke(state, config=...)`에
넘긴다. 분석은 `feature="analysis", key=analysis_id`, 채팅은 `feature="chat", key=chat_id`다.
**로그의 키로 trace를 찾는 동선이 양쪽 다 같아진다.**

`analyze`가 `analysis_id`를 받으려면 시그니처가 바뀐다. 지금은 `Transcript`만 받는다 —
port(`TranscriptAnalyzer`)에 인자를 하나 더하는 것까지가 이 이슈 범위다.

채팅에는 checkpointer가 붙어 `thread_id`가 추가로 필요하다. LangGraph가 `thread_id`를
LangSmith에 어떻게 싣는지는 **그때 context7으로 확인한다** — 기억으로 답하면 틀릴 자리다.

### 프로젝트를 환경별로 나눈다

`heymoa-ai-local` · `heymoa-ai-eval` · (나중에) `heymoa-ai-prod`.
지금은 이름만 나누는 것이지만, 나중에 LangSmith dataset으로 품질 평가를 돌릴 때
**평가 실행과 실사용 실행이 한 프로젝트에 섞이면 그때 가서 못 가른다.**

품질 평가 자체는 `tests/eval/`의 규칙 기반이 담당한다. LangSmith dataset·evaluator는
채팅 agent가 생길 때 붙인다 — 규칙으로는 대화 품질을 못 잰다.

## 4. 테스트

| 무엇 | 어떻게 | 계층 |
|---|---|---|
| 레벨이 설정대로 먹는가 | `caplog` | unit |
| uvicorn 로그가 두 번 안 찍히는가 | 핸들러 구성 검증 | unit |
| 성공 경로 로그가 남는가 | `caplog` | e2e |
| metadata에 도메인 키가 실리는가 | 가짜 모델로 config 확인 | integration |

LangSmith에 실제로 나가는지는 테스트하지 않는다. 네트워크와 과금이 걸리고,
껐을 때 안 나가는 것은 SDK 책임이다.

## 만들지 않는 것

| 무엇 | 왜 | 되돌리는 조건 |
|---|---|---|
| `X-Request-Id` 전파 | 값을 하려면 server가 헤더를 보내거나, 로그 수집기가 있거나, 인스턴스가 여럿이어야 하는데 셋 다 아니다. 지금 넣으면 우리가 만든 id를 우리 로그에만 찍고 끝인데 그건 `analysis_id`가 이미 하는 일이다. 게다가 202로 끊는 구조라 `ContextVar`가 큐를 못 건너가서 DTO나 큐 시그니처를 손대야 한다 | server가 `X-Request-Id`를 보내기 시작하거나 인스턴스가 둘 이상이 될 때 |
| JSON 로그 | 수집기가 없다. 지금 바꾸면 개발 중 읽기만 나빠진다 | 로그 수집기를 붙일 때 |
| OpenTelemetry · 메트릭 | 수집기도 대시보드도 없다. 아무 데도 안 보내는 계측만 남는다 | 배포 후 실제 부하를 보게 될 때 |
| 토큰 비용 집계 | LangSmith가 이미 보여준다 | 써보고 부족하면 |
| LangSmith dataset·evaluator | 지금 평가 대상은 markdown 3종이고 규칙으로 잡힌다 | 채팅 agent가 생길 때 |

## 성공 기준

- [ ] 분석 하나가 접수·시작·완료(또는 실패)될 때 로그가 남고 `analysis_id`로 이어진다
- [ ] 큐 대기 시간과 분석 소요 시간이 구분돼 보인다
- [ ] 로그 레벨을 설정으로 바꿀 수 있고, 같은 줄이 두 번 찍히지 않는다
- [ ] `LANGSMITH_TRACING`을 켜면 노드별 소요·토큰이 보이고 `run_key`로 찾을 수 있다. 끄면 아무것도 안 나간다
