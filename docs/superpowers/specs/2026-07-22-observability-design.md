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
# LangGraphAnalyzer.analyze 안에서
config = {"metadata": {"feature": "analysis", "run_key": analysis_id}}
await graph.ainvoke(state, config=config)
```

**헬퍼 함수로 빼지 않는다.** 지금 부르는 곳이 하나뿐이라 구현 하나짜리 추상이 된다.
채팅이 생겨서 실제로 같은 걸 두 번 쓰게 되면 그때 뽑는다.

대신 **키 이름을 규약으로 못박는다.** 공유해야 하는 건 코드가 아니라 이름이다.

| 키 | 분석 | 채팅 |
|---|---|---|
| `feature` | `"analysis"` | `"chat"` |
| `run_key` | `analysis_id` | `chat_id` |

이러면 LangSmith 프로젝트 하나에서 둘을 갈라 보고, **로그의 키로 trace를 찾는 동선이
양쪽 다 같아진다.**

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
| 완료 로그에 소요 시간이 남는가 | `caplog` | unit |
| metadata에 `feature`·`run_key`가 실리는가 | 가짜 모델로 config 확인 | integration |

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
| 전용 로깅 모듈 · `dictConfig` | uvicorn과 충돌하지 않는 걸 확인했다. `basicConfig` 한 줄로 끝난다 | uvicorn 로그까지 포맷을 통일해야 할 때 |
| `run_config()` 헬퍼 | 호출자가 하나다. 구현 하나짜리 추상 | 채팅이 같은 dict를 두 번째로 쓸 때 |
| 분석 시작 로그 | 접수·완료 시각과 분석 소요에서 큐 대기가 뺄셈으로 나온다 | 큐가 실제로 밀려서 대기 시간을 직접 봐야 할 때 |

## 성공 기준

- [ ] 분석 하나가 접수·완료(또는 실패)될 때 로그가 남고 `analysis_id`로 이어진다
- [ ] 완료 로그의 분석 소요로 큐 대기 시간을 계산할 수 있다
- [ ] 로그 레벨을 설정으로 바꿀 수 있다
- [ ] `LANGSMITH_TRACING`을 켜면 노드별 소요·토큰이 보이고 `run_key`로 찾을 수 있다. 끄면 아무것도 안 나간다
