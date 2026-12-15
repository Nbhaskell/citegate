import pytest
from pydantic import ValidationError

from citegate.config import Settings

VARIABLES = ["CITEGATE_OLLAMA_URL", "CITEGATE_ALLOW_HOSTED"]


def make(**env: str) -> Settings:
    """Settings from the given values only: no .env file and no process environment."""
    return Settings(_env_file=None, **env)  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in VARIABLES:
        monkeypatch.delenv(name, raising=False)


def test_defaults() -> None:
    s = make()
    assert s.ollama_url == "http://127.0.0.1:11434"
    assert s.allow_hosted is False


def test_reads_documented_variable_names(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CITEGATE_OLLAMA_URL", "https://gpu.example.test/")
    monkeypatch.setenv("CITEGATE_ALLOW_HOSTED", "true")
    s = Settings(_env_file=None)
    assert s.ollama_url == "https://gpu.example.test"
    assert s.allow_hosted is True


def test_empty_values_fall_back_to_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CITEGATE_OLLAMA_URL", "")
    monkeypatch.setenv("CITEGATE_ALLOW_HOSTED", "")
    s = Settings(_env_file=None)
    assert s.ollama_url == "http://127.0.0.1:11434"
    assert s.allow_hosted is False


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://host", "127.0.0.1:11434"])
def test_ollama_url_must_be_http(url: str) -> None:
    with pytest.raises(ValidationError):
        make(CITEGATE_OLLAMA_URL=url)
