# heymoa-agent — 에이전트용 안내

heymoa의 AI 서비스. FastAPI + LangGraph, 내부 전용입니다.
레포 규약(레이어·계약·브랜치·커밋)은 [`CLAUDE.md`](CLAUDE.md)에 있습니다. 그대로 따르세요.

이 파일은 **코드 리뷰를 할 때 지킬 것**만 담습니다.

## 리뷰는 한국어 존댓말로 씁니다

지적은 짧게, 근거는 구체적으로. 파일과 줄 번호를 답니다.

## 문제를 그림으로 보여주세요

**글로만 설명하지 마세요.** 흐름·구조·의존 관계가 걸린 지적은 mermaid로 그리면
한 번에 읽힙니다. GitHub 코멘트에서 mermaid가 그대로 렌더됩니다.

무엇이 잘못됐는지, 어디서 끊기는지를 그림에 표시해 주세요.

````markdown
```mermaid
sequenceDiagram
    participant R as 라우터
    participant Q as 큐
    participant C as 소비자
    R->>Q: enqueue(job)
    R-->>R: 202 반환하고 끝
    Q->>C: job만 건너간다
    Note over C: ContextVar는 못 건너와서<br/>여기서 값이 비어 있습니다
```
````

| 무엇을 설명하나 | 무엇으로 |
|---|---|
| 요청이 오가는 순서, 어디서 끊기는지 | `sequenceDiagram` |
| 구조·레이어·의존 방향 | `flowchart` |
| 상태가 바뀌는 규칙 | `stateDiagram-v2` |

## 지적 하나에 이 셋을 담아주세요

1. **무엇이 잘못됐나** — 한 문장
2. **어떻게 터지나** — 구체적인 입력이나 상황. "~할 수 있다"가 아니라 "A를 보내면 B가 된다"
3. **왜 그렇게 되나** — 코드의 어느 줄이 원인인지

추측이면 추측이라고 적어주세요. 확인 안 된 지적을 단정으로 쓰면
그걸 피하는 코드가 생기고, 그건 없는 함정을 피하는 구조로 남습니다.

## 이 레포에서 자주 걸리는 것

| | |
|---|---|
| 레이어 의존 | domain ← application ← infrastructure/presentation. `uv run lint-imports`가 강제합니다 |
| 계약 | 원본은 `../docs`의 `origin/main`입니다. 워킹 트리를 읽으면 남의 브랜치일 수 있습니다 |
| 비동기 경계 | 202로 끊고 큐에서 처리합니다. `ContextVar`가 큐를 못 건너갑니다 |
| 관측성 | 로그는 서비스 흐름만, 그래프 내부는 Langfuse가 봅니다. 노드 안에 로그를 넣지 않습니다 |
| 한국어 | 문서·커밋은 평어, 코드 주석은 존댓말. 영어를 한글로 음차하지 않습니다(`job` → `Job`) |
