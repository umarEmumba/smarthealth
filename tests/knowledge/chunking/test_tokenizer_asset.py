"""The vendored tokenizer is the embedder's tokenizer, byte for byte (Phase 5, D-15, A10, T-05-09)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml

from services.knowledge.chunking.tokens import (
    TOKENIZER_MODEL,
    TOKENIZER_PATH,
    TOKENIZER_REVISION,
    TOKENIZER_SHA256,
    TokenCounter,
    TokenizerAssetMismatch,
    load_token_counter,
)

COMPOSE = Path(__file__).resolve().parents[3] / "infra" / "docker-compose.yml"


def test_asset_hash_equals_the_pin() -> None:
    assert hashlib.sha256(TOKENIZER_PATH.read_bytes()).hexdigest() == TOKENIZER_SHA256
    assert TOKENIZER_PATH.stat().st_size == 711_649


def test_pinned_model_and_revision_equal_the_embedder_build_args() -> None:
    args = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]["embedder"]["build"]["args"]
    assert args["MODEL_NAME"] == TOKENIZER_MODEL
    assert args["MODEL_REVISION"] == TOKENIZER_REVISION


def test_counter_includes_the_special_tokens() -> None:
    assert TokenCounter()("hello world") == 4  # [CLS] hello world [SEP]
    assert load_token_counter() is load_token_counter()


def test_a_modified_copy_is_refused(tmp_path: Path) -> None:
    changed = tmp_path / "tokenizer.json"
    changed.write_bytes(TOKENIZER_PATH.read_bytes().replace(b"[CLS]", b"[CLX]", 1))
    with pytest.raises(TokenizerAssetMismatch) as raised:
        TokenCounter(changed)
    assert "[CLX]" not in str(raised.value)


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(TokenizerAssetMismatch):
        TokenCounter(tmp_path / "absent.json")
