"""캐시 키가 **실제 payload 까지 가는지**를 봅니다.

이 파일이 있는 이유는 하나입니다 — 이 배선은 틀려도 조용합니다.

    model.bind(prompt_cache_key=K).with_structured_output(...)   K 가 사라진다
    model.with_structured_output(..., prompt_cache_key=K)        payload 까지 간다

`with_structured_output` 이 binding 을 뚫고 밑의 모델에서 돌기 때문에 바깥 bind 의 kwargs 를
통째로 버립니다. 타입도 맞고 예외도 안 납니다. 실측에서 정확히 앞쪽 모양으로 628 호출을
돌렸는데 키가 프로세스를 나간 적이 없었고, `cacheReadTokens` 가 전부 0 이었습니다.

그래서 여기서는 runnable 을 뒤져 payload 를 직접 만듭니다. **지금은 이것 말고 이 실패를
잡을 방법이 없습니다.**
"""

from typing import Any, cast

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable
from langchain_openai import ChatOpenAI

from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.infrastructure.agent.live.model_io.invoke import bind_structured_output
from heymoa.infrastructure.agent.live.model_io.output import build_output_schema
from heymoa.infrastructure.agent.live.model_io.phrases import LivePhrases
from heymoa.infrastructure.llm.prompts.cache import MAX_CACHE_KEY, cache_key
from heymoa.infrastructure.policies.loading import load_policies

PHRASES = LivePhrases.from_phrases(load_policies().phrases)

_NOTE = parse_tsid("0HZX2K7M9Q4AF")
_KEY = "live-context:none:aaaa:NOTE"


def _key(
    *,
    call: str = "live-context",
    model_version: str = "gpt-5.6-luna/low",
    prompt_version: str = "sha256:aaaa",
    note_id: Tsid = _NOTE,
) -> str:
    return cache_key(call, model_version, prompt_version, note_id.to_string())


def _model() -> BaseChatModel:
    """배포와 같은 모양입니다 — Responses API 라 스키마가 `text.format` 으로 나갑니다."""
    return ChatOpenAI(model="gpt-5.6-luna", api_key="not-called", use_responses_api=True)


def _payload(runnable: Runnable[Any, Any], user: str = "USER") -> dict[str, Any]:
    """구조화 출력 runnable 이 감싸고 있는 모델을 꺼내 실제 요청 본문을 만듭니다."""
    binding = cast(Any, runnable).first.steps__["raw"]
    payload = binding.bound._get_request_payload(  # noqa: SLF001
        [SystemMessage("SYS"), HumanMessage(user)], **binding.kwargs
    )
    return cast(dict[str, Any], payload)


def test_prompt_cache_key가_payload에_실린다() -> None:
    payload = _payload(
        bind_structured_output(_model(), build_output_schema(40, 12, 7, 40, PHRASES), _KEY)
    )

    assert payload["prompt_cache_key"] == _KEY


def test_bind로_묶으면_키가_사라진다() -> None:
    """`bind_structured_output()` 가 존재하는 이유입니다. 이 배선으로 되돌아가면 여기서 걸립니다."""
    model = _model()
    bound = model.bind(prompt_cache_key=_KEY).with_structured_output(
        build_output_schema(40, 12, 7, 40, PHRASES),
        method="json_schema",
        strict=True,
        include_raw=True,
    )

    assert "prompt_cache_key" not in _payload(bound)


def test_스키마는_tool이_아니라_text_format으로_나간다() -> None:
    """출력 모양이 하나뿐이고 모델이 고를 여지가 없으므로 함수 호출 봉투를 씌우지 않습니다."""
    payload = _payload(
        bind_structured_output(_model(), build_output_schema(40, 12, 7, 40, PHRASES), _KEY)
    )

    assert "tools" not in payload
    assert payload["text"]["format"]["name"] == "live_context"


def test_키는_회의_프롬프트_강도로_갈린다() -> None:
    """강도는 요청 설정이라 prefix 에 들어갑니다. 키가 같으면 강도만 다른 두 배포가
    서로의 자리를 놓고 다툽니다."""
    assert _key() != _key(note_id=parse_tsid("0HZX2K7M9Q4AH"))
    assert _key() != _key(prompt_version="sha256:bbbb")
    assert _key() != _key(model_version="gpt-5.6-luna/minimal")


def test_키는_provider_상한_안에_들어간다() -> None:
    """넘으면 400 으로 cycle 이 죽습니다. 겹쳐도 최악은 캐시 미스입니다."""
    long = cache_key("agenda-final-" + "c" * 60, "gpt-5.6-luna/minimal", "sha256:aaaa", "r" * 60)

    assert len(long) <= MAX_CACHE_KEY


def test_서로_다른_cycle_에서_user_입력만_달라진다() -> None:
    """캐시 적중은 prefix 일치입니다. 스키마와 지시가 흔들리면 키가 같아도 못 씁니다."""
    schema = build_output_schema(40, 12, 7, 40, PHRASES)
    first = _payload(bind_structured_output(_model(), schema, _KEY), user="첫 batch")
    second = _payload(bind_structured_output(_model(), schema, _KEY), user="둘째 batch")

    assert first["text"] == second["text"]
    assert first["input"][0] == second["input"][0]
    assert first["input"][1] != second["input"][1]
    assert {key: value for key, value in first.items() if key != "input"} == {
        key: value for key, value in second.items() if key != "input"
    }


def test_스키마가_흔들리면_그_뒤가_전부_캐시에서_무효다() -> None:
    """스키마는 메시지보다 앞입니다. 실측에서 enum 만 5→23→41 로 바꾸니 세 호출 다
    캐시 읽기 0 에 쓰기만 났습니다 — 쓰기가 1.25배라 캐시가 없는 것보다 더 냅니다.
    """
    narrow = _payload(
        bind_structured_output(_model(), build_output_schema(5, 12, 7, 40, PHRASES), _KEY)
    )
    wide = _payload(
        bind_structured_output(_model(), build_output_schema(41, 12, 7, 40, PHRASES), _KEY)
    )

    assert narrow["text"] != wide["text"]


def test_live_호출의_키는_옮긴_뒤에도_같은_문자열이다() -> None:
    """키가 바뀌면 배포 직후 live 의 캐시 회계가 끊깁니다."""
    assert _key() == "live-context:low:aaaa:0HZX2K7M9Q4AF"
