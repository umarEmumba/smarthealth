"""Token counting with the embedder's own tokenizer (Phase 5, D-15, A10, ING-03).

The chunker's budget is only meaningful if its counts equal what the embedder sees, so the
knowledge package carries a vendored byte copy of the embedder container's
`/opt/model/tokenizer.json` (MiniLM, the model revision named below). The file is pinned by
SHA-256: `TokenCounter` hashes the exact bytes it is about to load and refuses anything else
(`TokenizerAssetMismatch`, T-05-09), so a modified tokenizer can never silently mis-size
chunks. `tests/knowledge/chunking/test_tokenizer_asset.py` ties `TOKENIZER_MODEL` and
`TOKENIZER_REVISION` to the embedder build args `MODEL_NAME` and `MODEL_REVISION` in
`infra/docker-compose.yml`.

`TokenCounter.__call__` returns the number of ids including [CLS] and [SEP] (the
post-processor adds them), with truncation and padding switched off, so a text over the model
window reports its real size instead of being clipped. The error type carries no text (D-34).

Half A rule (D-01, A13): the only third-party import is `tokenizers`; nothing here touches the
database, Temporal or the embedder client.
"""

from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path

from tokenizers import Tokenizer

TOKENIZER_PATH = Path(__file__).resolve().parent.parent / "assets" / "minilm-l6-v2" / "tokenizer.json"
TOKENIZER_SHA256 = "851ca67100d372ca3ae031a6abd168f53489eebfd7d89523f35c5c9b4d372c3c"
TOKENIZER_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
TOKENIZER_REVISION = "d13954661f83248295ba75c1ed411eef3b7b936e"


class TokenizerAssetMismatch(Exception):
    """The tokenizer file is missing, unreadable or differs from the pinned SHA-256.

    Carries no file content and no digest of the offending bytes (D-34).
    """

    def __init__(self, reason: str = "hash") -> None:
        self.reason = reason
        super().__init__(f"tokenizer asset mismatch: reason={reason} expected_model={TOKENIZER_MODEL}")


class TokenCounter:
    """`len(ids)` of a text under the vendored MiniLM tokenizer, specials included."""

    def __init__(self, path: Path = TOKENIZER_PATH) -> None:
        try:
            data = Path(path).read_bytes()
        except OSError:
            raise TokenizerAssetMismatch("unreadable") from None
        if hashlib.sha256(data).hexdigest() != TOKENIZER_SHA256:
            raise TokenizerAssetMismatch("hash")
        # Load the very bytes that were hashed, not the path again (no check-then-use gap).
        tokenizer = Tokenizer.from_buffer(data)
        tokenizer.no_truncation()
        tokenizer.no_padding()
        self._tokenizer = tokenizer

    def __call__(self, text: str) -> int:
        return len(self._tokenizer.encode(text).ids)


@lru_cache(maxsize=1)
def load_token_counter() -> TokenCounter:
    """One verified counter per process."""
    return TokenCounter()


__all__ = [
    "TOKENIZER_MODEL",
    "TOKENIZER_PATH",
    "TOKENIZER_REVISION",
    "TOKENIZER_SHA256",
    "TokenCounter",
    "TokenizerAssetMismatch",
    "load_token_counter",
]
