from citegate.api.schemas import ChatRequest
from citegate.cache import cacheable, key
from citegate.routing.rules import Rule, Step

R = Rule("r", [Step("fake", "fake", 30)], 60)


def req(**extra: object) -> ChatRequest:
    body = {"model": "fake", "messages": [{"role": "user", "content": "synthetic"}]}
    return ChatRequest.model_validate(body | extra)


def test_key_ignores_model_and_unknown_fields() -> None:
    assert key(R, req(temperature=0)) == key(R, req(model="x", temperature=0, user="u"))


def test_key_depends_on_rule_messages_tools_and_parameters() -> None:
    base = key(R, req(temperature=0))
    assert base != key(Rule("other", R.steps, 60), req(temperature=0))
    assert base != key(Rule("r", [Step("ollama", "m", 30)], 60), req(temperature=0))
    assert base != key(R, req(temperature=0, max_tokens=5))
    assert base != key(R, req(temperature=0, messages=[{"role": "user", "content": "x"}]))
    tools = [{"type": "function", "function": {"name": "t", "parameters": {}}}]
    assert base != key(R, req(temperature=0, tools=tools))


def test_only_temperature_zero_with_a_ttl_is_cached() -> None:
    assert cacheable(req(temperature=0), 60)
    assert not cacheable(req(temperature=0), 0)
    assert not cacheable(req(), 60)
    assert not cacheable(req(temperature=0.2), 60)
