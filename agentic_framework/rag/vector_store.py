"""Vector Store for Codebase RAG.

Stores code chunks with their embedding vectors, target project metadata,
and file modification signatures for incremental persistence across runs.
"""

import hashlib
import json
from pathlib import Path
from typing import List, Dict, Optional, Tuple
from agentic_framework.rag.indexer import CodeChunk
from agentic_framework.rag.embeddings import embedding_engine, cosine_similarity
from agentic_framework.config import settings
from agentic_framework.observability.logger import logger


class VectorStore:
    """In-memory and file-backed vector store for code retrieval."""

    def __init__(self, storage_path: Optional[Path] = None):
        self._explicit_storage_path = storage_path
        self.storage_path = storage_path or (Path(settings.CACHE_DIR) / "rag_index.json")
        self.target_dir: Optional[str] = None
        self.file_signatures: Dict[str, str] = {}
        self.chunks: List[CodeChunk] = []
        self.vectors: List[List[float]] = []

    def resolve_storage_path(self, target_dir: Optional[Path] = None) -> Path:
        """Compute storage path scoped to target project unless explicitly overridden."""
        if self._explicit_storage_path is not None:
            return self._explicit_storage_path
        if target_dir is None:
            return Path(settings.CACHE_DIR) / "rag_index.json"
        dir_hash = hashlib.sha256(str(target_dir.resolve()).encode("utf-8")).hexdigest()[:12]
        return Path(settings.CACHE_DIR) / f"rag_index_{dir_hash}.json"

    def clear(self) -> None:
        self.chunks.clear()
        self.vectors.clear()
        self.file_signatures.clear()
        self.target_dir = None

    def add_chunks(self, chunks: List[CodeChunk]) -> None:
        """Add and vectorize code chunks."""
        if not chunks:
            return

        texts = [
            f"{c.file_path} {c.symbol_name or ''} {c.symbol_type or ''}\n{c.content}"
            for c in chunks
        ]
        new_vectors = embedding_engine.embed_batch(texts)
        self.chunks.extend(chunks)
        self.vectors.extend(new_vectors)

    def similarity_search(
        self, query: str, top_k: int = 5, file_filter: Optional[str] = None
    ) -> List[Tuple[CodeChunk, float]]:
        """Query vector store using cosine similarity."""
        if not self.chunks:
            return []

        q_vec = embedding_engine.embed_text(query)
        scored: List[Tuple[CodeChunk, float]] = []

        for chunk, vec in zip(self.chunks, self.vectors):
            if file_filter and file_filter not in chunk.file_path:
                continue

            score = cosine_similarity(q_vec, vec)
            scored.append((chunk, score))

        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k]

    def save(
        self,
        target_dir: Optional[Path] = None,
        file_signatures: Optional[Dict[str, str]] = None,
    ) -> None:
        """Persist index and file signatures to disk."""
        if target_dir is not None:
            self.target_dir = str(target_dir.resolve())
            self.storage_path = self.resolve_storage_path(target_dir)
        if file_signatures is not None:
            self.file_signatures = dict(file_signatures)

        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "target_dir": self.target_dir,
            "file_signatures": self.file_signatures,
            "chunks": [c.__dict__ for c in self.chunks],
            "vectors": self.vectors,
        }
        try:
            with open(self.storage_path, "w", encoding="utf-8") as f:
                json.dump(data, f)
        except Exception as e:
            logger.warning(f"Failed to persist RAG index: {e}")

    def load(self, expected_target_dir: Optional[Path] = None) -> bool:
        """Load index from disk if present and matching the expected target project."""
        if expected_target_dir is not None:
            self.storage_path = self.resolve_storage_path(expected_target_dir)

        if not self.storage_path.exists():
            return False

        try:
            with open(self.storage_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            saved_dir = data.get("target_dir")
            if expected_target_dir is not None and saved_dir:
                if Path(saved_dir).resolve() != expected_target_dir.resolve():
                    return False

            self.target_dir = saved_dir
            self.file_signatures = data.get("file_signatures", {})
            self.chunks = [CodeChunk(**c) for c in data.get("chunks", [])]
            self.vectors = data.get("vectors", [])
            return bool(self.chunks) and len(self.chunks) == len(self.vectors)
        except Exception:
            return False


vector_store = VectorStore()
