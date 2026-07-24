# 규약 검사 hook

브랜치명·커밋 제목 규약을 커밋 직전에 검사한다. CI `convention` 잡과 같은
`scripts/check-conventions.sh`를 부르므로 두 벌로 갈라지지 않는다.

활성화는 클론당 1회다.

```bash
git config core.hooksPath .githooks
```

`--no-verify`로 우회할 수 있다. 이건 빨리 알려주는 장치이고 강제는 CI가 담당한다.
