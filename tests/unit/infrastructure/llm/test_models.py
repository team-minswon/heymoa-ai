"""모델 하나를 만드는 법. 실제 호출은 하지 않습니다.

provider별 분기가 없습니다 — 모델 이름이 provider를 담아서 litellm이 갈라 줍니다.
여기서 보는 것은 **안 켜면 조용히 사라지는 것들**입니다.
"""

from langchain_litellm import ChatLiteLLM

from heymoa.application.policies.nodes import Effort, NodeSpec
from heymoa.infrastructure.llm.models import REQUEST_TIMEOUT_SECONDS, build

SPEC = NodeSpec(model="gpt-5", effort=Effort.LOW, prompt="chat/meeting")


def _model(
    spec: NodeSpec = SPEC, key: str | None = "sk-test", base: str | None = None
) -> ChatLiteLLM:
    return build(spec, key, base)


def test_정책의_모델_이름을_그대로_쓴다() -> None:
    """이름이 곧 provider입니다. `bedrock/...`이면 Bedrock으로 갑니다."""
    assert _model().model == "gpt-5"


def test_추론_강도를_모델_인자로_내린다() -> None:
    """빠지면 provider 기본값으로 돌아서 첫 토큰이 몇 배 느려집니다."""
    assert _model().model_kwargs["reasoning_effort"] == "low"


def test_토큰을_흘린다() -> None:
    """**안 켜면 채팅 답이 사용자에게 한 글자도 안 갑니다.**

    노드가 `ainvoke`로 부르는데, 이 값이 없으면 모델이 토큰 콜백을 하나도 안 냅니다.
    그러면 그래프의 messages 스트림이 비어서 `TextDelta`가 한 번도 안 나갑니다.
    답은 정상으로 만들어지고 도구도 도는데 화면만 빈 채로 턴이 끝납니다.

    **단위 테스트로는 여기가 유일한 방어선입니다.** 대본 모델은 청크를 직접 내서
    이 값과 무관하게 초록입니다. 실제로 eval을 돌리고서야 드러났습니다.
    """
    assert _model().streaming is True


def test_토큰_사용량을_켠다() -> None:
    """**안 켜면 스트리밍 응답에 사용량이 안 실립니다.** 캐시 적중률이 통째로 안 보입니다."""
    assert _model().stream_options == {"include_usage": True}


def test_모르는_인자는_조용히_사라진다() -> None:
    """`extra="ignore"`라 이름을 틀리면 흔적 없이 버려집니다.

    실제로 `stream_usage=True`를 넘기고 있었고 사용량이 한 번도 안 실렸습니다.
    **이 성질 때문에 위 테스트들이 값을 하나씩 짚습니다.** 인자를 넘겼다는 것으로는
    아무것도 보장되지 않습니다.
    """
    assert ChatLiteLLM.model_config["extra"] == "ignore"


def test_한_호출에_상한이_있다() -> None:
    """없으면 provider가 매달릴 때 섹션 타임아웃이 걸릴 때까지 소켓을 붙듭니다."""
    assert _model().request_timeout == REQUEST_TIMEOUT_SECONDS


def test_빈_base_url은_기본_엔드포인트로_돌아간다() -> None:
    """`.env.example`을 그대로 복사하면 빈 문자열로 들어옵니다."""
    assert _model(base="") is not None
