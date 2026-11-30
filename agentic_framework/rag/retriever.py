"""Hybrid Code Retriever for Codebase RAG.

Combines full-corpus exact lexical/symbol matching with deterministic dense
vector semantics and incremental file-signature caching.
"""

import re
from pathlib import Path
from typing import List, Dict, Any, Optional
from agentic_framework.config import settings
from agentic_framework.rag.embeddings import embedding_engine, cosine_similarity
from agentic_framework.rag.indexer import CodebaseIndexer, CodeChunk
from agentic_framework.rag.vector_store import vector_store


class CodeRetriever:
    """Retrieves relevant code snippets and symbols from target project."""

    def __init__(self, target_dir: Optional[Path] = None):
        self._explicit_target_dir = target_dir.resolve() if target_dir is not None else None
        self.target_dir = self._explicit_target_dir or settings.get_target_path().resolve()
        self.indexer = CodebaseIndexer(self.target_dir)

    def _current_target_dir(self) -> Path:
        if self._explicit_target_dir is not None:
            return self._explicit_target_dir
        return settings.get_target_path().resolve()

    @staticmethod
    def _compute_file_signatures(files: List[Path], root: Path) -> Dict[str, str]:
        sigs: Dict[str, str] = {}
        for f in files:
            try:
                st = f.stat()
                rel = str(f.relative_to(root)).replace("\\", "/")
                sigs[rel] = f"{st.st_mtime_ns}:{st.st_size}"
            except Exception:
                continue
        return sigs

    def initialize_index(self, force_rebuild: bool = False) -> int:
        """Load cached RAG index if unchanged, or rebuild incrementally."""
        self.target_dir = self._current_target_dir()
        self.indexer = CodebaseIndexer(self.target_dir)
        files = self.indexer.discover_files()
        current_sigs = self._compute_file_signatures(files, self.target_dir)

        if not force_rebuild:
            loaded_ok = (
                bool(vector_store.chunks)
                and vector_store.target_dir == str(self.target_dir)
            ) or vector_store.load(expected_target_dir=self.target_dir)

            if loaded_ok and vector_store.file_signatures == current_sigs:
                return len(vector_store.chunks)

        chunks = self.indexer.index_codebase()
        vector_store.clear()
        vector_store.add_chunks(chunks)
        vector_store.save(target_dir=self.target_dir, file_signatures=current_sigs)
        return len(chunks)

    @staticmethod
    def _extract_query_terms(query: str) -> List[str]:
        expanded = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", query)
        raw_tokens = [t for t in re.split(r"[\s,;:()\[\]{}]+", query.lower()) if len(t) > 1]
        split_tokens = [t for t in re.split(r"[\W_]+", expanded.lower()) if len(t) > 1]
        return list(dict.fromkeys(raw_tokens + split_tokens))

    def search(self, query: str, top_k: int = 5, file_filter: Optional[str] = None) -> List[Dict[str, Any]]:
        """Full-corpus hybrid search combining symbol/lexical matching and vector similarity."""
        if not vector_store.chunks or vector_store.target_dir != str(self._current_target_dir()):
            self.initialize_index(force_rebuild=False)

        if not vector_store.chunks:
            return []

        results: List[Dict[str, Any]] = []
        q_lower = query.lower()
        q_terms = self._extract_query_terms(query)
        q_vec = embedding_engine.embed_text(query)

        # Score EVERY chunk across both dense vector space and lexical/symbol matches
        for chunk, vec in zip(vector_store.chunks, vector_store.vectors):
            if file_filter and file_filter not in chunk.file_path:
                continue

            v_score = max(0.0, cosine_similarity(q_vec, vec))
            lexical_score = 0.0
            content_lower = chunk.content.lower()
            path_lower = chunk.file_path.lower()

            if chunk.symbol_name:
                sym_lower = chunk.symbol_name.lower()
                if sym_lower in q_lower:
                    lexical_score += 0.55
                elif any(t in sym_lower for t in q_terms):
                    lexical_score += 0.30

            if any(t in path_lower for t in q_terms):
                lexical_score += 0.20

            if q_terms:
                token_hits = sum(1 for t in q_terms if t in content_lower)
                lexical_score += (token_hits / len(q_terms)) * 0.45

            lexical_score = min(1.0, lexical_score)

            # Combined hybrid score (55% deterministic vector, 45% full-corpus lexical/symbol)
            hybrid_score = (v_score * 0.55) + (lexical_score * 0.45)

            results.append({
                "chunk_id": chunk.chunk_id,
                "file_path": chunk.file_path,
                "start_line": chunk.start_line,
                "end_line": chunk.end_line,
                "symbol_name": chunk.symbol_name,
                "symbol_type": chunk.symbol_type,
                "language": chunk.language,
                "content": chunk.content,
                "relevance_score": round(hybrid_score, 3),
            })

        results.sort(key=lambda x: x["relevance_score"], reverse=True)
        return results[:top_k]

    def format_context_for_prompt(self, query: str, top_k: int = 4) -> str:
        """Format retrieved code chunks into clean markdown for LLM prompt injection."""
        matches = self.search(query, top_k=top_k)
        if not matches:
            return "No matching code context found in codebase."

        context_blocks = []
        for idx, m in enumerate(matches, 1):
            symbol_info = f" (Symbol: {m['symbol_name']})" if m["symbol_name"] else ""
            block = (
                f"### Context [{idx}] {m['file_path']}:{m['start_line']}-{m['end_line']}{symbol_info}\n"
                f"```{m['language']}\n"
                f"{m['content']}\n"
                f"```"
            )
            context_blocks.append(block)

        return "\n\n".join(context_blocks)


retriever = CodeRetriever()
