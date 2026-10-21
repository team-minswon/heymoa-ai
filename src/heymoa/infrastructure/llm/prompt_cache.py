"""모델 호출이 함께 쓰는 `prompt_cache_key` 규칙입니다.

키는 요청 본문에 실려야 효과가 있습니다. `with_structured_output` 바깥의 `bind` 로 붙이면 조용히
버려지므로, 부르는 쪽은 `with_structured_output(..., prompt_cache_key=key)` 로 넘깁니다.
"""

__all__ = ["MAX_CACHE_KEY", "cache_key"]


MAX_CACHE_KEY = 64
"""provider 상한입니다. 넘으면 400 이고 회차 전체가 죽습니다.

`ResolvedPrompt.version` 이 `sha256:` + 64 hex 라 그대로 쓰면 71자이고, 접두사와 note id 를
더하면 97자가 됩니다. 실측에서 332 호출이 전부 이 400 이었습니다.
"""

_VERSION_CHARS = 8
"""프롬프트 지문에서 쓰는 자릿수입니다.

키는 캐시를 **가르기만** 하면 되고 무결성을 증명할 필요가 없습니다. 8 자리면 프롬프트가
바뀌었을 때 옛 캐시를 안 물기에 충분합니다.
"""


def cache_key(call: str, model_version: str, prompt_version: str, scope: str) -> str:
    """캐시 적중을 호출 지점·모델·프롬프트·범위별로 따로 세는 키를 만듭니다.

    적중은 prefix 일치로 정해집니다. GPT-5.6 부터는 provider 가 캐시 라우팅을 스스로 하고
    키는 캐시 회계를 가르는 데만 쓰입니다 — 키당 분당 요청 권고도 그 이전 모델의 규칙입니다.

    `call` 을 섞는 것은 호출 지점마다 prefix 가 서로 다르기 때문이고, 프롬프트 지문을 섞는 것은
    프롬프트가 바뀐 뒤의 적중을 옛 것과 섞어 세지 않기 위해서입니다.

    **모델 버전도 섞습니다.** `reasoning.effort` 는 요청 설정이고 요청 설정은 캐시 prefix 에
    들어갑니다 — 강도만 다른 두 배포(또는 두 측정 팔)의 적중을 한 키로 섞어 세지 않습니다.

    Args:
        scope: 적중을 묶어 셀 단위입니다. 회의 중 호출은 노트 id, 회의 뒤 호출은 실행 id 입니다.
    """
    digest = prompt_version.rsplit(":", 1)[-1][:_VERSION_CHARS]
    tier = model_version.rsplit("/", 1)[-1]
    key = f"{call}:{tier}:{digest}:{scope}"
    # 자르는 것이 400 보다 낫습니다 — 키가 겹쳐도 최악이 캐시 미스인데, 400 은 cycle 을 죽입니다.
    return key[:MAX_CACHE_KEY]
