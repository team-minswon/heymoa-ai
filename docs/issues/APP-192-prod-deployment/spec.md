# APP-192 운영 배포 구성

AWS 리소스는 이미 있다. 여기서 정하는 것은 리포가 그 위에 어떻게 올라가는가다.
리소스 ID는 Linear 「AWS (아키텍처 / 비용 / 성능 / 권한)」 문서가 갖는다. 여기 복사하지 않는다.

## 구조

```mermaid
flowchart TB
    subgraph gh["GitHub"]
        push["dev에 push"]
        actions["Actions<br/>OIDC로 역할 위임"]
    end
    subgraph aws["AWS"]
        sm["Secrets Manager<br/>`heymoa/ai/prod` · `rds!db-…`"]
        subgraph ec2["EC2 heymoa-ai · public2"]
            deploy["`deploy.sh`"]
            app["컨테이너 :8000<br/>uvicorn"]
        end
        rds[("RDS `heymoa_ai`")]
    end
    server["heymoa-app<br/>heymoa-server"]

    push --> actions -->|"SSM SendCommand"| deploy --> app
    app -->|"기동할 때마다"| sm
    app --> rds
    server -->|":8000"| app
    app -->|"https://api.heymoa.app"| server
```

## 환경 셋

`APP_ENV`가 가른다. 기본은 `local`이라 아무것도 안 정하면 지금과 똑같이 동작한다.

| | `local` | `dev` | `prod` |
|---|---|---|---|
| 설정 출처 | `.env` 파일 | 환경변수 | **Secrets Manager** |
| DB | 로컬 postgres (compose) | CI 서비스 컨테이너 | RDS `heymoa_ai` |
| 도는 곳 | 개발자 기계 | GitHub Actions | EC2 `heymoa-ai` |
| compose | `docker-compose.yml` | 없음 (CI가 직접) | `deploy/compose.yml` |

`dev`에 서버를 두지 않는다. 지금 EC2는 prod 하나뿐이고, 설정만 미리 갈라두면 나중에 dev
인스턴스를 띄울 때 코드는 안 고쳐도 된다. 띄우는 순간이 이 결정을 뒤집는 시점이다.

## 설정이 흐르는 경로

`Settings`가 소스를 넷 본다. 위가 이긴다.

```mermaid
flowchart LR
    env["환경변수"] --> S["Settings"]
    sm["Secrets Manager<br/>`APP_ENV=prod`일 때만"] --> S
    dotenv["`.env` 파일"] --> S
    default["기본값"] --> S
```

환경변수를 시크릿보다 위에 두는 이유는 사고 났을 때 재배포 없이 덮을 수 있어야 하기
때문이다. 시크릿을 최우선으로 두면 잘못된 값이 들어갔을 때 손쓸 자리가 없다.

**시크릿은 컨테이너가 기동할 때마다 읽는다.** 파일로 떨구거나 이미지에 굳히지 않는다.
RDS 마스터 비밀번호가 7일마다 회전하는데, 배포 시점에 읽어 환경변수로 박으면 회전 뒤
재연결하는 순간 인증이 깨진다. 기동할 때 읽으면 `docker restart` 하나로 회복된다.

`migrations/env.py`도 `Settings()`를 쓰므로 alembic이 같은 경로를 그대로 탄다.

## DB 접속 문자열

자격증명과 주소를 다른 곳에서 가져와 합친다.

| 조각 | 어디서 | 왜 |
|---|---|---|
| user · password | `rds!db-…` (RDS 관리형) | 7일마다 회전한다. 복사하면 썩는다 |
| host · db 이름 | `DATABASE_URL_TEMPLATE` 환경변수 | 시크릿이 아니다. compose에 커밋한다 |

```
DATABASE_URL_TEMPLATE=postgresql+psycopg://{user}:{password}@<endpoint>:5432/heymoa_ai
```

전용 DB 유저를 만들지 않고 마스터를 쓴다. 전용 유저는 회전이 안 붙어서 비밀번호를 사람이
관리해야 하는데, 그게 회전을 도입한 이유를 지운다. 대신 ai가 `postgres` 데이터베이스까지
볼 수 있다는 것을 받아들인다.

## 만들 파일

| 파일 | 무엇 |
|---|---|
| `src/heymoa_ai/infrastructure/config.py` | `app_env` 추가, Secrets Manager 소스 |
| `src/heymoa_ai/infrastructure/aws_secrets.py` | 시크릿을 읽어 dict로 돌려주는 소스 |
| `deploy/compose.yml` | 운영용. 로컬 `docker-compose.yml`과 섞지 않는다 |
| `deploy/deploy.sh` | pull · build · migrate · up |
| `.github/workflows/cd.yml` | dev push → OIDC → SSM SendCommand |
| `docs/decisions/` | ADR 한 장 |

## 서빙

`uvicorn` 단독, 워커 하나를 유지한다. 지금 `Dockerfile`이 하는 그대로다. 근거와 뒤집는
조건은 [`docs/design/serving.md`](../../design/serving.md)에 있다.

포트는 `0.0.0.0:8000`에 묶는다. heymoa-server가 다른 EC2에서 붙기 때문이다. 인터넷 노출은
`heymoa-ai-sg`가 막는다.

## 안 하는 것

마이그레이션을 `Dockerfile`의 `CMD`에 넣지 않는다. 지금은 인스턴스가 하나라 문제가 없지만
늘어나면 동시에 돌아 서로를 밟는다. `deploy.sh`의 별도 스텝으로 둔다.

ECR을 쓰지 않는다. EC2에서 직접 빌드한다. 이미지 하나를 위해 레지스트리와 arm64 빌드
러너를 사는 값이 지금은 비싸다. 빌드가 EC2를 흔들기 시작하면 그때 옮긴다.

무중단 배포를 하지 않는다. `up -d --build`는 컨테이너를 교체하는 동안 몇 초 끊긴다.
내부 서비스이고 heymoa-server가 재시도를 갖는다.

heymoa-server의 `application-prod.yml`은 여기서 안 고친다. 그 리포의 일이다.
