# APP-268 구현 계획

## 구조

```
chat/tools/
├── spec.py            ToolSpec · ToolReturn · 모델 이름 규칙
├── http.py            request() · bearer() · FailureError
├── result.py          ToolResult (APP-267)
├── registry.py        모아서 이름 옮기고 자격으로 거른다
└── providers/
    ├── __init__.py    pkgutil로 SPECS 수집
    ├── linear.py      SPECS 4개
    ├── github.py      SPECS 3개
    ├── notes.py       SPECS 2개
    └── transcripts.py SPECS 1개
```

새 연동은 `providers/`에 파일 하나다. import 목록도 등록 튜플도 없다.

## 내부 도구도 provider로 둔다

`notes`·`transcripts`는 자격이 필요 없지만 같은 폴더에 둔다. 외부 도구만 수집하면
규약이 둘이 되고, 다음 사람이 어느 쪽인지 배워야 한다. 자격 키가 `None`인 것으로 갈린다.

## 검사 테스트가 조건이다

자동 수집은 오타 하나로 도구가 조용히 사라진다. 명시 목록이었다면 import 에러로 즉시
드러날 것이 런타임에 "그 도구가 없네"로만 나타난다.

`tests/unit/test_tool_providers.py`가 본다.

| 무엇 | 왜 |
|---|---|
| 모든 모듈이 `SPECS`를 내놓는가 | 안 내놓으면 그 파일의 도구가 통째로 빠진다 |
| 폴더가 비어 있지 않은가 | 수집이 통째로 실패하면 나머지 검사가 공허하다 |
| 이름이 `provider.action` 형식인가 | SSE `tool` 필드에 그대로 나간다 |
| 모델 이름에 점이 없는가 | **OpenAI가 점을 거절한다.** 첫 요청이 400으로 죽는다 |
| 이름이 겹치지 않는가 | 겹치면 뒤가 앞을 덮어 도구 하나가 사라진다 |
| 쓰기 도구가 `WRITE_TOOLS`에 자동으로 드는가 | 게이트 등록을 따로 안 해도 되게 |
| 외부 도구의 자격 키가 provider 이름과 같은가 | 다르면 `tools_for`가 못 거른다 |

## GitHub을 Linear와 같은 사슬로

| | 전 | 후 |
|---|---|---|
| 도구 | `create_issue` 1개 | `list_repos` · `search_issues` · `create_issue` |
| 탐색 → 생성 | 없음. 모델이 `owner/name`을 지어냄 | `list_repos`가 실제 목록을 준다 |
| 실패 사유 | `HTTPStatusError`로 뭉갬 | `describe`가 `message`와 `errors[]`를 옮긴다 |

`describe`는 **provider가 자기 오류 본문을 사람 말로 옮기는 자리**다. `request()`가
그 자리를 인자로 열어 둬서, 새 provider가 빠뜨리면 상태 코드만 나가는 것이 눈에 띈다.

404를 "권한이 없을 수도 있다"로 옮긴다. GitHub은 접근 권한이 없는 저장소도 404로
가리는데 그대로 전하면 유저가 있지도 않은 오타를 찾는다.

## 안 하는 것

- **권한 모델은 APP-269다.** `ToolSpec`에 profile 범위와 결과 크기 상한을 더하는 것은 다음 이슈다
- **`_redact_ids`는 그대로다.** Linear 조회 결과의 UUID가 SSE 요약에 나가면 안 된다
- provider를 클래스로 만들지 않았다. 모듈이 이미 묶음 단위이고, 클래스를 더하면
  `SPECS` 위에 층이 하나 더 생긴다. 규약 강제는 검사 테스트가 한다
