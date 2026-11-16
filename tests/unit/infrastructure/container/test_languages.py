"""사용자가 주입한 정책 수치는 두 언어가 공유하고 문구만 갈라집니다."""

from dataclasses import replace

from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.container.assembly import policy_languages as _policy_languages
from heymoa.infrastructure.policies.loading import load_policies


def test_주입한_예산을_영어에서도_그대로_사용합니다() -> None:
    ko = load_policies()
    tools = ko.tools.model_copy(update={"http_timeout_seconds": 13.0})
    custom = replace(ko, tools=tools)
    choices = _policy_languages(custom)
    assert (
        choices[Language.KO] is custom,
        choices[Language.EN].tools is tools,
        choices[Language.EN].language,
        choices[Language.EN].chat.progress.reporting,
    ) == (True, True, Language.EN, "I'm organizing what I found.")


def test_기본_한국어와_영어_지시문을_각자_읽습니다() -> None:
    choices = _policy_languages(None)
    assert (
        choices[Language.KO].language,
        choices[Language.EN].language,
        choices[Language.KO].prompt_fallbacks == choices[Language.EN].prompt_fallbacks,
    ) == (Language.KO, Language.EN, False)
