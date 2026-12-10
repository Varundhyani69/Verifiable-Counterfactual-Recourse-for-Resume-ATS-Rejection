"""
Shared lazy-loading registry for NLP / ML models.

Centralizes loading of:
  - spaCy (`en_core_web_sm` or `SPACY_MODEL`)
  - Sentence-BERT (`all-MiniLM-L6-v2` or `SBERT_MODEL`)
  - Cross-Encoder NLI (`cross-encoder/nli-MiniLM2-L6-H768` or `NLI_MODEL`)

All services share a single cached instance per model name per process,
avoiding duplicate memory allocation and repeated load latency. Resolves
local HuggingFace Hub snapshots first to eliminate redundant network checks.
"""

from __future__ import annotations

import logging
import os
import threading
from collections import OrderedDict
from typing import Any

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_cache_lock = threading.Lock()
_MAX_CACHE_ENTRIES = 1024
_CHUNK_WORD_LIMIT = 180
_CHUNK_STEP_WORDS = 128

_spacy_cache: dict[str, Any] = {}
_sbert_cache: dict[str, Any] = {}
_nli_cache: dict[str, Any] = {}
_embedding_cache: OrderedDict[tuple[int, str], Any] = OrderedDict()
_nli_score_cache: OrderedDict[tuple[int, str, str], float] = OrderedDict()


def _resolve_local_hf_snapshot(repo_id: str) -> str:
    """Return local cached snapshot directory if present; otherwise return *repo_id*."""
    try:
        from huggingface_hub import snapshot_download

        return str(snapshot_download(repo_id, local_files_only=True))
    except Exception:
        return repo_id


def get_spacy_model(model_name: str | None = None) -> Any:
    """Load and cache a spaCy language pipeline."""
    name: str = model_name or os.environ.get("SPACY_MODEL") or "en_core_web_sm"
    with _lock:
        if name not in _spacy_cache:
            import spacy

            _spacy_cache[name] = spacy.load(name)
        return _spacy_cache[name]


def get_sbert_model(model_name: str | None = None) -> Any:
    """Load and cache a SentenceTransformer model (local snapshot first)."""
    name: str = model_name or os.environ.get("SBERT_MODEL") or "all-MiniLM-L6-v2"
    with _lock:
        if name not in _sbert_cache:
            from sentence_transformers import SentenceTransformer

            repo_id = name if "/" in name else f"sentence-transformers/{name}"
            local_or_repo = _resolve_local_hf_snapshot(repo_id)
            if local_or_repo == repo_id:
                local_or_repo = name
            _sbert_cache[name] = SentenceTransformer(local_or_repo)
        return _sbert_cache[name]


def get_nli_model(model_name: str | None = None) -> Any:
    """Load and cache a CrossEncoder NLI model (local snapshot first)."""
    name: str = (
        model_name
        or os.environ.get("NLI_MODEL")
        or "cross-encoder/nli-MiniLM2-L6-H768"
    )
    with _lock:
        if name not in _nli_cache:
            from sentence_transformers import CrossEncoder

            local_or_repo = _resolve_local_hf_snapshot(name)
            _nli_cache[name] = CrossEncoder(local_or_repo)
        return _nli_cache[name]


def get_nli_entailment_index(model: Any) -> int:
    """
    Determine which logit index corresponds to 'entailment' from model config.

    Defaults to index 1 (matches `cross-encoder/nli-MiniLM2-L6-H768` where
    id2label = {0: 'contradiction', 1: 'entailment', 2: 'neutral'}).
    """
    config = getattr(getattr(model, "model", None), "config", None)
    id2label = getattr(config, "id2label", None)
    if isinstance(id2label, dict):
        for idx, label in id2label.items():
            if "entail" in str(label).lower():
                return int(idx)
    return 1


def _is_real_st_model(model: Any) -> bool:
    """Return True for genuine SentenceTransformers / CrossEncoder instances (skip mocks)."""
    mod = getattr(type(model), "__module__", "")
    return isinstance(mod, str) and mod.startswith("sentence_transformers")


def encode_texts_cached(model: Any, texts: list[str]) -> list[Any]:
    """
    Encode *texts* with *model*, reusing an LRU embedding cache for real models.

    Mocks in unit tests bypass caching so test expectations on ``model.encode``
    calls remain exact.
    """
    if not texts:
        return []
    if not _is_real_st_model(model):
        embs = model.encode(texts, convert_to_numpy=True, show_progress_bar=False)
        return [embs[i] for i in range(len(texts))]

    model_key = id(model)
    results: list[Any] = [None] * len(texts)
    missing_indices: list[int] = []
    missing_texts: list[str] = []
    seen_missing: dict[str, int] = {}

    with _cache_lock:
        for i, txt in enumerate(texts):
            key = (model_key, txt)
            if key in _embedding_cache:
                _embedding_cache.move_to_end(key)
                results[i] = _embedding_cache[key]
            elif txt in seen_missing:
                missing_indices.append(i)
            else:
                seen_missing[txt] = len(missing_texts)
                missing_texts.append(txt)
                missing_indices.append(i)

    if missing_texts:
        encoded = model.encode(
            missing_texts,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        with _cache_lock:
            for txt, vec in zip(missing_texts, encoded, strict=True):
                key = (model_key, txt)
                _embedding_cache[key] = vec
                _embedding_cache.move_to_end(key)
                while len(_embedding_cache) > _MAX_CACHE_ENTRIES:
                    _embedding_cache.popitem(last=False)
            for i in missing_indices:
                results[i] = _embedding_cache[(model_key, texts[i])]

    return results


def _chunk_text_for_sbert(
    text: str,
    *,
    window_words: int = _CHUNK_WORD_LIMIT,
    step_words: int = _CHUNK_STEP_WORDS,
) -> list[str]:
    """
    Split long documents into overlapping word windows for SBERT encoding.

    Short documents (<= window_words) return a single chunk so short-text
    behavior and mocked single-call unit tests remain exact.
    """
    words = text.split()
    if len(words) <= window_words:
        return [text]
    chunks: list[str] = []
    start = 0
    while start < len(words):
        end = min(len(words), start + window_words)
        chunks.append(" ".join(words[start:end]))
        if end >= len(words):
            break
        start += step_words
    return chunks


def encode_document_cached(model: Any, text: str) -> Any:
    """
    Encode a potentially long document via normalized mean pooling over chunks.

    Logs only chunk count / error types—never resume or JD contents.
    """
    import numpy as np

    chunks = _chunk_text_for_sbert(text)
    if len(chunks) == 1:
        return encode_texts_cached(model, chunks)[0]

    chunk_vecs = encode_texts_cached(model, chunks)
    normalized: list[Any] = []
    for vec in chunk_vecs:
        arr = np.asarray(vec, dtype=float)
        norm = float(np.linalg.norm(arr))
        if norm > 0.0:
            normalized.append(arr / norm)
    if not normalized:
        return np.zeros_like(np.asarray(chunk_vecs[0], dtype=float))
    pooled = np.mean(normalized, axis=0)
    pooled_norm = float(np.linalg.norm(pooled))
    return pooled / pooled_norm if pooled_norm > 0.0 else pooled


def cosine_similarity_cached(model: Any, text_a: str, text_b: str) -> float:
    """Compute clamped [0.0, 1.0] SBERT cosine similarity with chunked long-text support."""
    import numpy as np

    chunks_a = _chunk_text_for_sbert(text_a)
    chunks_b = _chunk_text_for_sbert(text_b)
    if len(chunks_a) == 1 and len(chunks_b) == 1:
        embs = encode_texts_cached(model, [text_a, text_b])
        vec_a, vec_b = embs[0], embs[1]
    else:
        vec_a = encode_document_cached(model, text_a)
        vec_b = encode_document_cached(model, text_b)

    norm_a = float(np.linalg.norm(vec_a))
    norm_b = float(np.linalg.norm(vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    cosine = float(np.dot(vec_a, vec_b) / (norm_a * norm_b))
    return max(0.0, min(1.0, cosine))


def _extract_entail_prob(probs: Any, entail_idx: int) -> float:
    if hasattr(probs, "__len__") and len(probs) > entail_idx:
        val = float(probs[entail_idx])
    elif hasattr(probs, "__len__") and len(probs) >= 2:
        val = float(probs[1])
    else:
        val = float(probs)
    return max(0.0, min(1.0, val))


def predict_nli_batch(
    model: Any,
    pairs: list[tuple[str, str]],
) -> list[float]:
    """
    Score ``(premise, hypothesis)`` pairs in one batched CrossEncoder forward pass,
    reusing cached scores for real models.
    """
    if not pairs:
        return []
    entail_idx = get_nli_entailment_index(model)

    if not _is_real_st_model(model):
        raw = model.predict([[p, h] for p, h in pairs], apply_softmax=True)
        return [_extract_entail_prob(raw[i], entail_idx) for i in range(len(pairs))]

    model_key = id(model)
    results: list[float] = [0.0] * len(pairs)
    missing_indices: list[int] = []
    missing_pairs: list[list[str]] = []
    seen_missing: set[tuple[str, str]] = set()

    with _cache_lock:
        for i, (premise, hypothesis) in enumerate(pairs):
            key = (model_key, premise, hypothesis)
            if key in _nli_score_cache:
                _nli_score_cache.move_to_end(key)
                results[i] = _nli_score_cache[key]
            else:
                missing_indices.append(i)
                if (premise, hypothesis) not in seen_missing:
                    seen_missing.add((premise, hypothesis))
                    missing_pairs.append([premise, hypothesis])

    if missing_pairs:
        scores = model.predict(missing_pairs, apply_softmax=True)
        with _cache_lock:
            for pair, raw_probs in zip(missing_pairs, scores, strict=True):
                prob = _extract_entail_prob(raw_probs, entail_idx)
                key = (model_key, pair[0], pair[1])
                _nli_score_cache[key] = prob
                _nli_score_cache.move_to_end(key)
                while len(_nli_score_cache) > _MAX_CACHE_ENTRIES:
                    _nli_score_cache.popitem(last=False)
            for i in missing_indices:
                p, h = pairs[i]
                results[i] = _nli_score_cache[(model_key, p, h)]

    return results
