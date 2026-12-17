"""
EduPredict AI - Neural Embedding Engine (Gemini Embeddings API)
Generates dense semantic embeddings using Google's `gemini-embedding-001`
(with automatic model discovery fallback) for true neural semantic retrieval.
Keeps memory footprint minimal (<10 MB) for Render free-tier deployment.
"""

import os
from typing import List, Optional
import numpy as np

try:
    import httpx
    HTTPX_AVAILABLE = True
except ImportError:
    HTTPX_AVAILABLE = False


GEMINI_EMBED_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:embedContent"
)
GEMINI_BATCH_EMBED_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:batchEmbedContents"
)
GEMINI_MODELS_LIST_URL = "https://generativelanguage.googleapis.com/v1beta/models"

DEFAULT_EMBEDDING_DIM = 768
_CACHED_EMBED_MODEL: Optional[str] = None
_LAST_EMBED_STATUS = {
    "active": False,
    "model": None,
    "dimensions": 0,
    "detail": "not_invoked",
}


def is_neural_embedding_configured() -> bool:
    """Returns True when a Gemini API key and httpx client are available."""
    key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    return bool(key and HTTPX_AVAILABLE)


def get_last_embedding_status() -> dict:
    """Returns diagnostic status from the most recent neural embedding request."""
    return dict(_LAST_EMBED_STATUS)


def _l2_normalize(vec: List[float]) -> List[float]:
    arr = np.array(vec, dtype=np.float32)
    norm = float(np.linalg.norm(arr))
    if norm > 0:
        arr = arr / norm
    return arr.tolist()


def _discover_embedding_models(client: "httpx.Client", api_key: str) -> List[str]:
    """Queries Gemini ListModels API for active embedding models supporting embedContent."""
    try:
        res = client.get(GEMINI_MODELS_LIST_URL, headers={"x-goog-api-key": api_key})
        if res.status_code != 200:
            return []
        models = res.json().get("models") or []
        found: List[str] = []
        for m in models:
            methods = m.get("supportedGenerationMethods") or []
            if "embedContent" in methods or "batchEmbedContents" in methods:
                raw_name = (m.get("name") or "").removeprefix("models/").strip()
                if raw_name:
                    found.append(raw_name)
        # Prefer gemini-embedding-* over legacy embedding-*
        gemini_first = [m for m in found if "gemini" in m.lower()]
        others = [m for m in found if "gemini" not in m.lower()]
        return gemini_first + others
    except Exception:
        return []


def embed_texts(
    texts: List[str],
    task_type: str = "RETRIEVAL_DOCUMENT",
    output_dim: int = DEFAULT_EMBEDDING_DIM,
    timeout_seconds: float = 15.0,
) -> Optional[List[List[float]]]:
    """
    Generates L2-normalized dense neural embeddings for a list of strings.
    `task_type` should be 'RETRIEVAL_DOCUMENT' when indexing chunks and
    'RETRIEVAL_QUERY' when embedding search queries.
    Returns None if API key is missing or all embedding models fail.
    """
    global _CACHED_EMBED_MODEL, _LAST_EMBED_STATUS

    if not texts:
        return []

    api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    if not api_key or not HTTPX_AVAILABLE:
        _LAST_EMBED_STATUS = {
            "active": False,
            "model": None,
            "dimensions": 0,
            "detail": "missing_api_key",
        }
        return None

    configured = os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001").strip()
    candidates: List[str] = []
    for m in [_CACHED_EMBED_MODEL, configured, "gemini-embedding-001", "text-embedding-004"]:
        if m and m not in candidates:
            candidates.append(m)

    discovered = False
    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            idx = 0
            while idx < len(candidates):
                model_name = candidates[idx]
                idx += 1

                if len(texts) == 1:
                    req_body = {
                        "model": f"models/{model_name}",
                        "content": {"parts": [{"text": texts[0]}]},
                        "taskType": task_type,
                    }
                    if "gemini-embedding" in model_name:
                        req_body["outputDimensionality"] = output_dim
                    url = GEMINI_EMBED_URL.format(model=model_name)
                else:
                    requests_payload = []
                    for t in texts:
                        item = {
                            "model": f"models/{model_name}",
                            "content": {"parts": [{"text": t}]},
                            "taskType": task_type,
                        }
                        if "gemini-embedding" in model_name:
                            item["outputDimensionality"] = output_dim
                        requests_payload.append(item)
                    req_body = {"requests": requests_payload}
                    url = GEMINI_BATCH_EMBED_URL.format(model=model_name)

                res = client.post(
                    url,
                    headers={
                        "Content-Type": "application/json",
                        "x-goog-api-key": api_key,
                    },
                    json=req_body,
                )

                if res.status_code == 404:
                    _LAST_EMBED_STATUS = {
                        "active": False,
                        "model": model_name,
                        "dimensions": 0,
                        "detail": "http_404",
                    }
                    if not discovered:
                        discovered = True
                        for dm in _discover_embedding_models(client, api_key):
                            if dm not in candidates:
                                candidates.append(dm)
                    continue

                if res.status_code != 200:
                    err_snippet = res.text[:250]
                    _LAST_EMBED_STATUS = {
                        "active": False,
                        "model": model_name,
                        "dimensions": 0,
                        "detail": f"http_{res.status_code}: {err_snippet}",
                    }
                    print(f"[Embedding Engine] Error {res.status_code} ({model_name}): {err_snippet}")
                    return None

                data = res.json()
                vectors: List[List[float]] = []
                if len(texts) == 1:
                    vals = (data.get("embedding") or {}).get("values")
                    if vals:
                        vectors.append(_l2_normalize(vals))
                else:
                    for emb in data.get("embeddings") or []:
                        vals = emb.get("values")
                        if vals:
                            vectors.append(_l2_normalize(vals))

                if len(vectors) == len(texts):
                    _CACHED_EMBED_MODEL = model_name
                    dims = len(vectors[0]) if vectors else 0
                    _LAST_EMBED_STATUS = {
                        "active": True,
                        "model": model_name,
                        "dimensions": dims,
                        "detail": "ok",
                    }
                    return vectors

                _LAST_EMBED_STATUS = {
                    "active": False,
                    "model": model_name,
                    "dimensions": 0,
                    "detail": "vector_count_mismatch",
                }
                return None
    except Exception as e:
        _LAST_EMBED_STATUS = {
            "active": False,
            "model": _CACHED_EMBED_MODEL,
            "dimensions": 0,
            "detail": f"exception: {e}",
        }
        print(f"[Embedding Engine] Exception: {e}")
        return None

    return None


def embed_query(query_text: str, output_dim: int = DEFAULT_EMBEDDING_DIM) -> Optional[List[float]]:
    """Generates an L2-normalized neural embedding vector for a search query."""
    if not query_text or not query_text.strip():
        return None
    vectors = embed_texts([query_text], task_type="RETRIEVAL_QUERY", output_dim=output_dim)
    if vectors and len(vectors) == 1:
        return vectors[0]
    return None
