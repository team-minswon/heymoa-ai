# APP-267 구현 계획

## 우리 타입을 만들지 않고 LangChain 규약에 싣는다

`ToolResult`를 만들어 우리끼리 돌리면 `ToolNode`가 그것을 모른다. 도구는 `BaseTool`
계약상 문자열을 돌려줘야 하고, 그래서 예전 구현이 성패를 문자열 접두 마커로 실었다.

LangChain에 이미 자리가 있다. context7으로 확인했다.

```python
@tool("linear_create_issue", response_format="content_and_artifact")
async def linear_create_issue(...) -> tuple[str, ToolResult]:
    return result.text, result
```

`ToolNode`가 `ToolMessage.content`와 `.artifact`로 나눠 담는다. 모델은 `content`만 보고
우리는 `artifact`로 성패와 링크를 읽는다. 마커를 붙였다 떼는 일이 통째로 사라진다.

```mermaid
flowchart LR
    subgraph 전
        T1["도구<br/>\x00tool-error\x00 + 문구"] --> M1["ToolMessage.content"]
        M1 --> D1["_demark<br/>마커를 벗겨 status로"]
    end
    subgraph 후
        T2["도구<br/>(text, ToolResult)"] --> M2["ToolMessage<br/>content + artifact"]
        M2 --> D2["_mark_failure<br/>artifact.failed를 status로"]
    end
```

## 유니온을 없애는 방법

`_post`가 `str | dict`를 돌려주는 것이 `isinstance` 11곳의 원인이다. 모듈 안에서만 사는
`_FailureError`로 올리고 각 도구가 경계에서 한 번 잡는다.

- `_post` · `_linear`는 성공값만 돌려준다. 실패는 예외다
- 도구 함수가 `except _FailureError`로 잡아 `failure(...)`로 바꾼다
- **`_FailureError`는 모듈 밖으로 안 나간다.** 나가면 `ToolNode`가 다시 던져 턴이 죽는다

## 도구 여덟 전부를 바꾼다

외부 도구만 바꾸면 규약이 둘이 되어 다음 사람이 어느 쪽인지 배워야 한다.
`notes`·`search`는 실패를 안 내지만 같은 모양으로 둔다.

## 덤: url을 추측하지 않는다

`_finished`가 SSE `url`을 `body.split()`에서 `http`로 시작하는 첫 단어로 만들고 있었다.
조회 결과에 섞인 남의 링크가 "만든 리소스"로 나간다. `ToolResult.url`을 도구가 명시한다.

이건 **동작 변경**이다. 조회 도구의 `tool_call_result`에 붙던 `url`이 사라진다.
계약상 `url`은 "생성·수정된 리소스 링크"라 조회에 붙던 것이 애초에 틀렸다.

## 안 하는 것

- 실패 전파 방식은 그대로다. 도구 실패는 계속 반환값이고 예외가 아니다
- `_redact_ids`는 남긴다. Linear 조회 결과의 UUID가 SSE 요약에 나가면 안 된다
- `notes_read`의 "그 노트는 이 워크스페이스에 없습니다"는 계속 success다.
  경계 위반을 실패로 볼지는 별개 판단이고 이 이슈 범위가 아니다
