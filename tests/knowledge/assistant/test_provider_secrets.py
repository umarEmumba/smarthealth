"""Key hygiene for the assistant provider (Phase 10, 10-03 Task 1; T-10-12, T-10-15, C-2).

The key is a `SecretStr`, read once when the SDK client is built, and must be absent from every
repr, str, exception, log event and tracked file.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

import anthropic
import httpx2
import pytest
import structlog.testing

from services.knowledge.assistant import providers_anthropic
from services.knowledge.assistant.config import AssistantSettings
from services.knowledge.assistant.providers import LLMMessage, LLMRequest, ProviderError
from services.knowledge.assistant.providers_anthropic import AnthropicProvider
from tests.knowledge.assistant.test_provider_anthropic import FakeMessageStream, FakeSdkClient

REPO_ROOT = Path(__file__).resolve().parents[3]
KEY = "sk-ant-test-hygiene-0123456789"
PROMPT_CANARY = "PROMPT-CANARY-5d2e8b0a-do-not-log"

# Assembled at run time so this file does not match its own scan.
_PREFIX = "sk-" + "ant-"
KEY_SHAPES = (
    re.compile(_PREFIX + r"(?:api|admin)\d{2}-[A-Za-z0-9_\-]{20,}"),
    re.compile(_PREFIX + r"[A-Za-z0-9_\-]{40,}"),
)

SCAN_ROOTS = ("services", "infra", "tests", "docs")
SCAN_FILES = (".env.example", "pyproject.toml")
SCAN_SUFFIXES = {".py", ".md", ".yml", ".yaml", ".toml", ".json", ".txt", ".html", ".sql", ".ini", ".cfg", ".env", ".example", ".sh", ""}
SKIP_DIRS = {"__pycache__", ".pytest_cache", "node_modules", ".venv", ".git"}


def find_key_shaped_strings(paths: list[Path]) -> list[str]:
    """`path:line` of every key-shaped string (never the matched text itself)."""
    hits: list[str] = []
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            if any(shape.search(line) for shape in KEY_SHAPES):
                hits.append(f"{path}:{number}")
    return hits


def _tracked_candidates() -> list[Path]:
    candidates: list[Path] = []
    for root in SCAN_ROOTS:
        base = REPO_ROOT / root
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if path.is_file() and not (set(path.parts) & SKIP_DIRS) and path.suffix in SCAN_SUFFIXES:
                candidates.append(path)
    candidates.extend(REPO_ROOT / name for name in SCAN_FILES if (REPO_ROOT / name).is_file())
    return candidates


def _request() -> LLMRequest:
    return LLMRequest(system="system", messages=(LLMMessage("user", PROMPT_CANARY),), max_output_tokens=100)


@pytest.fixture(autouse=True)
def _no_ambient_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


def test_repr_and_str_of_the_provider_and_the_settings_never_hold_the_key() -> None:
    settings = AssistantSettings(_env_file=None, ANTHROPIC_API_KEY=KEY)
    provider = AnthropicProvider(settings)
    for text in (repr(provider), str(provider), repr(settings), str(settings), repr(settings.model_dump()), settings.model_dump_json()):
        assert KEY not in text
    assert settings.anthropic_api_key is not None and settings.anthropic_api_key.get_secret_value() == KEY


async def test_a_failing_call_logs_neither_the_key_nor_the_prompt(capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    class Recorder:
        def __init__(self) -> None:
            self.events: list[tuple[str, dict[str, Any]]] = []

        def warning(self, event: str, **fields: Any) -> None:
            self.events.append((event, fields))

        info = error = warning

    # structlog caches bound loggers, so the module logger is swapped for a recorder: the check is not vacuous.
    recorder = Recorder()
    monkeypatch.setattr(providers_anthropic, "log", recorder)
    echo = anthropic.APIConnectionError(message=f"{KEY} {PROMPT_CANARY}", request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    client = FakeSdkClient(FakeMessageStream(["x"], raise_on_enter=echo))
    provider = AnthropicProvider(AssistantSettings(_env_file=None, ANTHROPIC_API_KEY=KEY), client=client)

    with structlog.testing.capture_logs() as entries:
        with pytest.raises(ProviderError) as caught:
            await asyncio.wait_for(_drain(provider), timeout=5)

    assert recorder.events == [("assistant.provider.error", {"code": "provider_unavailable", "sdk_error": "APIConnectionError"})]
    captured = capfd.readouterr()
    sinks = {
        "recorded": repr(recorder.events),
        "entries": repr(entries),
        "stdout": captured.out,
        "stderr": captured.err,
        "exception": f"{caught.value!s} {caught.value!r}",
    }
    for name, text in sinks.items():
        assert KEY not in text, f"the key reached {name}"
        assert PROMPT_CANARY not in text, f"prompt text reached {name}"


async def _drain(provider: AnthropicProvider) -> list[Any]:
    return [item async for item in provider.stream(_request())]


def test_the_scanner_flags_key_shaped_strings_and_the_repo_has_none(tmp_path: Path) -> None:
    # Positive control: a planted string of each real shape is found, so a clean repo is not a blind scan.
    planted = tmp_path / "planted.txt"
    planted.write_text(f"{_PREFIX}api03-{'A1b2C3d4' * 4}\n{_PREFIX}{'Zz9' * 20}\nnothing here\n")
    assert [hit.rsplit(":", 1)[1] for hit in find_key_shaped_strings([planted])] == ["1", "2"]
    assert find_key_shaped_strings([_write(tmp_path, f"{_PREFIX}test-short-fixture-123")]) == []

    candidates = _tracked_candidates()
    assert len(candidates) > 50, "the scan found suspiciously few files"
    assert find_key_shaped_strings(candidates) == []


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "fixture.txt"
    path.write_text(text)
    return path
