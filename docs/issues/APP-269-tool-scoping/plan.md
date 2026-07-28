# APP-269 구현 계획

## 방향을 뒤집는다

이슈에는 "`ToolSpec`에 어느 profile에서 쓸 수 있는지를 담는다"고 적었다. 반대로 간다.

**profile이 provider를 고른다.** `ToolSpec`이 profile 이름을 알면 도구가 대화 종류에
묶여서 provider를 재사용할 수 없다. 의존이 바깥으로 나가는 방향이기도 하다.

```mermaid
flowchart LR
    subgraph 안 하는 것
        S1["ToolSpec<br/>profiles=('meeting',)"] -.-> P1["AgentProfile"]
    end
    subgraph 하는 것
        P2["AgentProfile<br/>tools={'linear', 'notes'}"] --> S2["ToolSpec.provider"]
    end
```

`ToolSpec.provider`는 계약 이름의 앞부분(`linear.create_issue` → `linear`)이라
새 필드가 아니다. profile이 그 단위로 고른다.

## `tools=bool` → `tools=frozenset[str]`

전부 아니면 전무를 없앤다. provider가 넷이면 도구 30~40개가 매 턴 프롬프트에 실린다.

`ALL_PROVIDERS`는 **레지스트리에서 가져온다.** 이름을 손으로 적어두면 새 provider를
붙였을 때 어느 profile도 그것을 못 본다.

## 지금은 범위를 안 좁힌다

`meeting`과 `workspace` 둘 다 provider 전부를 본다. **좁히는 것은 제품 판단이고,
워크스페이스 질의에서 이슈를 만드는 흐름을 이미 쓰고 있다** (승인 통합 테스트가
`scope="workspace"`로 Linear 이슈를 만든다).

구조는 갈라 둘 수 있게 열어 뒀다. 좁힐지는 사람이 정한다.

## 결과 상한을 한 곳으로

`notes_read`만 자기 안에서 8000자로 잘랐고 나머지는 무제한이었다. 도구가 늘 때마다
자르는 것을 기억해야 하면 언젠가 빠뜨린다. 실제로 빠뜨렸다.

`ToolSpec.max_chars`(기본 4000, `notes.read`만 8000)를 `registry.clamp`가 한 곳에서
적용한다. 그래프의 `_clamped`가 `ToolNode` 결과를 지나가게 한다.

**행 단위로 자른다.** 글자 수로 자르면 `- App (APP) · id: abc123`이 반토막 나서
모델이 다음 도구 호출에 쓸 id를 잃는다.

## 안 하는 것

- 그래프 라우팅은 APP-270이다. 여기서는 무엇을 바인딩할지만 정한다
- `excludes_current_note`는 그대로다. 그건 검색 범위지 도구 권한이 아니다
