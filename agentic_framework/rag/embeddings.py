"""Vector Embedding Engine.

Provides deterministic, zero-dependency dense embeddings for code and text
retrieval using signed SHA-256 feature hashing over identifier-aware tokens
and n-gram bigrams.
"""

import hashlib
import math
import re
from typing import List


def cosine_similarity(vec_a: List[float], vec_b: List[float]) -> float:
    """Compute cosine similarity between two float vectors."""
    if len(vec_a) != len(vec_b) or not vec_a:
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class EmbeddingEngine:
    """Embeds code snippets and search queries into deterministic normalized dense vectors."""

    VECTOR_DIM = 128

    def _tokenize(self, text: str) -> List[str]:
        """Extract code tokens, splitting camelCase/snake_case identifiers and bigrams."""
        # Split camelCase / PascalCase boundaries before lowercasing
        expanded = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
        clean = re.sub(r"[\W_]+", " ", expanded.lower())
        tokens = [t for t in clean.split() if len(t) > 1]
        # Add adjacent bigrams for local syntactic/semantic context
        bigrams = [f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1)]
        return tokens + bigrams

    def embed_text(self, text: str) -> List[float]:
        """Produce a deterministic, L2-normalized 128-dimensional dense vector."""
        vec = [0.0] * self.VECTOR_DIM
        tokens = self._tokenize(text)
        if not tokens:
            return vec

        for token in tokens:
            # Deterministic cross-process hash via SHA-256 + signed feature hashing
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            bucket = int.from_bytes(digest[:4], "big") % self.VECTOR_DIM
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[bucket] += sign

        # L2 Normalize
        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0:
            vec = [v / norm for v in vec]

        return vec

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        """Batch vectorization."""
        return [self.embed_text(t) for t in texts]


embedding_engine = EmbeddingEngine()
