# 규약 검사 hook

브랜치명·커밋 제목 규약을 커밋 직전에 검사합니다. CI `convention` 잡과 같은
`scripts/check-conventions.sh`를 부르므로 두 벌로 갈라지지 않습니다.

활성화는 클론당 1회입니다.

```bash
git config core.hooksPath .githooks
```

`--no-verify`로 우회할 수 있습니다. 이건 빨리 알려주는 장치이고 강제는 CI가 담당합니다.

## worktree를 쓴다면 주의

`git config core.hooksPath`는 저장소 공용 `.git/config`에 저장되어 **모든 worktree에
동시에 걸립니다.** 한 worktree에서 켜면 다른 worktree의 커밋도 이 hook을 탑니다.

그래서 **워커(무인 세션)는 이 설정을 영구로 켜지 마세요.** hook 동작을 한 번 확인만
하고 싶다면 그 커밋 명령에만 거세요. 공용 config를 건드리지 않습니다.

```bash
git -c core.hooksPath=.githooks commit -m "..."
```
