#!/usr/bin/env bash
# EC2 heymoa-ai에서 도는 배포 스크립트입니다. CD가 SSM으로 이걸 부르고, 사람이 직접 돌려도 됩니다.
#
# 시크릿은 앱이 기동할 때 Secrets Manager에서 직접 읽습니다. **딱 하나만 예외입니다** —
# OTel의 `GRAFANA_CLOUD_OTLP_TOKEN`은 여기서 꺼내 환경으로 넘깁니다(APP-255).
# `opentelemetry-instrument`가 **프로세스 시작 시점에** 그 값을 읽어서, 앱이 lifespan에서
# 읽는 것으로는 이미 늦기 때문입니다.
#
# **새 컨테이너가 헬스체크를 못 넘기면 이전 이미지로 되돌립니다.** 안 그러면 기동에 실패한
# 컨테이너가 운영에 남아 heymoa-server의 AI 호출이 통째로 끊깁니다. CD가 빨갛게 되는 것과
# 서비스가 죽는 것은 다른 문제입니다.
#
# **되돌아가는 것은 앱뿐입니다.** 마이그레이션은 이미 적용된 채로 남습니다 — alembic에
# downgrade를 자동으로 걸면 데이터가 사라질 수 있어서 그건 사람이 판단합니다. 우리
# 마이그레이션은 컬럼·테이블 추가가 대부분이라 이전 앱이 새 스키마 위에서 대체로 돕니다.
# 파괴적 마이그레이션(컬럼 삭제·타입 변경)을 넣을 때는 이 전제가 깨지므로, 그런 변경은
# 앱 배포와 분리해서 두 번에 나눠 올리세요.
set -Eeuo pipefail

readonly SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
readonly PROJECT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
readonly COMPOSE_FILE="${SCRIPT_DIR}/compose.yml"
readonly BRANCH="${DEPLOY_BRANCH:-dev}"
# compose.yml의 `image:`와 같아야 합니다. 다르면 롤백이 엉뚱한 이미지를 되살립니다.
readonly IMAGE="heymoa-ai:local"
# compose.yml의 `container_name:`과 같아야 합니다. 롤백 기준을 여기서 읽습니다.
readonly CONTAINER="heymoa-ai"
readonly HEALTH_URL="http://127.0.0.1:8000/health"
readonly HEALTH_ATTEMPTS=30
# 앱은 정상인데 프롬프트만 못 올린 경우입니다. 롤백 실패(1)와 구분해야 대응이 갈립니다.
readonly EXIT_PROMPTS_FAILED=2

compose() { docker compose -f "${COMPOSE_FILE}" "$@"; }

# 코드의 instruction 상수는 **fallback일 뿐**이라, 이걸 안 돌리면 Langfuse에 등록된 옛
# production 프롬프트가 이겨서 모델이 받는 지시가 안 바뀝니다. 예외도 경고도 안 납니다.
#
# **헬스체크를 통과한 뒤에 합니다.** 되돌릴 배포에서 프롬프트만 앞서가면 되살아난 옛 코드가
# 새 지시를 받습니다.
#
# **실패해도 앱을 되돌리지 않습니다.** Langfuse 장애로 서비스를 내릴 이유가 없습니다.
# **다만 배포는 실패로 보고합니다** — 되돌리지 않는 것과 성공이라고 말하는 것은 다릅니다.
# 그 상태는 "앱은 새것, 지시는 옛것"이라 사람이 봐야 합니다.
register_prompts() {
    echo "== 프롬프트 등록"
    if compose run --rm --no-deps app python -m scripts.register_prompts; then
        return 0
    fi
    echo "프롬프트 등록에 실패했습니다. **앱은 새것인데 모델은 옛 지시로 돕니다.**" >&2
    echo "Langfuse를 고친 뒤 이 줄을 직접 돌리세요:" >&2
    echo "  docker compose -f ${COMPOSE_FILE} run --rm --no-deps app \\" >&2
    echo "      python -m scripts.register_prompts" >&2
    return 1
}

# 통과하면 0, 60초 안에 못 넘기면 1입니다.
wait_for_health() {
    local attempt
    for attempt in $(seq 1 "${HEALTH_ATTEMPTS}"); do
        if curl --fail --silent --max-time 3 "${HEALTH_URL}" >/dev/null; then
            echo "   정상 (${attempt}회째)"
            return 0
        fi
        sleep 2
    done
    return 1
}

for command_name in git docker curl aws jq; do
    if ! command -v "${command_name}" >/dev/null 2>&1; then
        echo "필요한 명령이 없습니다: ${command_name}" >&2
        exit 1
    fi
done

cd "${PROJECT_DIR}"

echo "== OTel 토큰을 시크릿에서 꺼냅니다"
# 값이 프로세스 인자나 셸 히스토리에 남지 않게 파이프로만 흘립니다.
# `jq -e`가 키가 없거나 null이면 실패시킵니다 — 없는 채로 진행하면 compose의 `:?`가
# 뒤늦게 막고, 그때는 컨테이너가 이미 교체되던 중일 수 있습니다.
export GRAFANA_CLOUD_OTLP_TOKEN
if ! GRAFANA_CLOUD_OTLP_TOKEN="$(
    aws secretsmanager get-secret-value \
        --region "${AWS_REGION:-ap-northeast-2}" \
        --secret-id "${APP_SECRET_ID:-heymoa/ai/prod}" \
        --query SecretString --output text --no-cli-pager |
        jq -er '.GRAFANA_CLOUD_OTLP_TOKEN'
)"; then
    echo "시크릿에서 GRAFANA_CLOUD_OTLP_TOKEN을 읽지 못했습니다." >&2
    echo "값은 base64(\"인스턴스ID:glc_토큰\")이고 glc_ 토큰 자체가 아닙니다." >&2
    exit 1
fi
# 배포가 끝나거나 중간에 죽어도 환경에 남기지 않습니다.
trap 'unset GRAFANA_CLOUD_OTLP_TOKEN' EXIT
echo "   읽었습니다 (${#GRAFANA_CLOUD_OTLP_TOKEN}자)"

echo "== 코드를 받습니다 (${BRANCH})"
git fetch --prune origin "${BRANCH}"
git checkout "${BRANCH}"
git reset --hard "origin/${BRANCH}"
echo "   $(git rev-parse --short HEAD) $(git log -1 --format=%s)"

echo "== 되돌릴 지점을 잡습니다"
# **태그가 아니라 실행 중인 컨테이너에서 잡습니다.** `${IMAGE}` 태그는 "지금 도는 것"이
# 아니라 "마지막으로 빌드한 것"입니다. 빌드가 성공하고 마이그레이션이 실패하면 컨테이너는
# 이전 이미지로 계속 도는데 태그만 새 이미지로 옮겨가서, 다음 배포가 그 검증 안 된 이미지를
# 롤백 대상으로 삼습니다. 되돌렸는데 더 깨지는 최악의 경우입니다.
#
# 빌드 전에 잡는 것도 필요합니다 — `compose build`가 같은 태그를 덮어쓰기 때문입니다.
previous_image=""
if previous_image="$(docker inspect --format '{{.Image}}' "${CONTAINER}" 2>/dev/null)"; then
    echo "   실행 중인 컨테이너의 이미지: ${previous_image:7:12}"
else
    previous_image=""
    echo "   도는 컨테이너가 없습니다. 되돌릴 지점 없이 진행합니다"
fi

echo "== 이미지를 만듭니다"
# 빌드가 실패하면 여기서 멈춥니다. 기존 컨테이너는 계속 돕니다.
compose build app

echo "== 마이그레이션"
# `Dockerfile`의 CMD가 아니라 여기서 돌립니다. 인스턴스가 늘면 동시에 돌아 서로를 밟습니다.
compose run --rm --no-deps app alembic upgrade head

echo "== 컨테이너를 교체합니다"
# **`set -e`에 맡기지 않습니다.** 여기서 그냥 죽으면 아래 롤백 분기에 도달하지 못합니다.
# `up`은 이미지 문제만이 아니라 로깅 드라이버 초기화·포트 충돌·디스크로도 실패하고,
# `container_name`이 고정이라 그 시점엔 기존 컨테이너가 이미 사라진 뒤일 수 있습니다.
# 실패를 잡아서 헬스체크 실패와 같은 경로로 보냅니다.
replaced=1
if compose up -d app; then
    replaced=0
else
    echo "컨테이너 교체가 실패했습니다. 되돌릴 수 있으면 되돌립니다." >&2
fi

echo "== 헬스체크"
if [ "${replaced}" -eq 0 ] && wait_for_health; then
    compose ps app
    register_prompts || exit "${EXIT_PROMPTS_FAILED}"
    exit 0
fi

if [ "${replaced}" -eq 0 ]; then
    echo "헬스체크가 60초 안에 통과하지 못했습니다." >&2
fi
echo "최근 로그입니다." >&2
compose logs --tail 50 app >&2 || true

if [ -z "${previous_image}" ]; then
    echo "되돌릴 이전 이미지가 없습니다 (도는 컨테이너가 없었습니다). 그대로 두고 끝냅니다." >&2
    echo "이전에 뜬 것이 없으므로 이 실패로 끊긴 트래픽은 없습니다." >&2
    exit 1
fi

echo "== 이전 이미지로 되돌립니다: ${previous_image:7:12}" >&2
docker tag "${previous_image}" "${IMAGE}"
compose up -d --force-recreate app

echo "== 되돌린 뒤 헬스체크" >&2
if wait_for_health; then
    echo "이전 버전으로 복구했습니다. 배포는 실패입니다." >&2
    exit 1
fi

# 여기까지 오면 이전 이미지도 안 뜹니다. 앱이 아니라 바깥(DB·시크릿·네트워크)이 문제일
# 가능성이 큽니다. 사람이 봐야 합니다.
echo "되돌린 뒤에도 헬스체크가 실패합니다. 앱 밖(DB·시크릿·네트워크)을 확인하세요." >&2
compose logs --tail 50 app >&2
exit 1
