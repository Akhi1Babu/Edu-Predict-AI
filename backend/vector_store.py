"""
EduPredict AI - Persistent Hybrid Vector Store & PDF Ingestion Engine
Handles:
1. PDF document parsing and text extraction using pypdf.
2. Paragraph-aware chunking with metadata/header filtering.
3. Dual embeddings: Neural Semantic Embeddings (`gemini-embedding-001`) + Sublinear TF-IDF & BM25.
4. Hybrid Retrieval combining Keyword (BM25 + TF-IDF) and Neural Semantic Search via
   Reciprocal Rank Fusion (RRF), weighted fusion, Score Consistency, and MMR Diversity.
"""

import os
import io
import re
import json
import hashlib
import numpy as np
from datetime import datetime
from typing import List, Dict, Any, Optional

from embedding_engine import (
    embed_texts,
    embed_query,
    is_neural_embedding_configured,
    get_last_embedding_status,
    DEFAULT_EMBEDDING_DIM,
)

try:
    # pyrefly: ignore [missing-import]
    import pypdf  # type: ignore
    PYPDF_AVAILABLE = True
except ImportError:
    PYPDF_AVAILABLE = False


def is_valid_chunk(text: str) -> bool:
    """Filters out document titles, decorative dividers, and syllabus section headers."""
    t = text.strip()
    if not t:
        return False
    # Divider lines
    if re.match(r'^[=\-_*#~]{3,}$', t):
        return False
    # Module/Unit/Chapter headings
    if re.match(r'^(module|chapter|unit|section|part)\s+\d+[\s\:\-]', t, re.IGNORECASE):
        return False
    # Institutional / Departmental headers
    if re.match(r'^(department of|faculty of|university of|course code|syllabus|curriculum|academic year)[\s\:\-]', t, re.IGNORECASE):
        return False
    # Short lines ending with colon
    if t.endswith(':') and len(t.split()) < 15:
        return False
    # Uppercase headers without periods
    if t.isupper() and len(t.split()) <= 12 and not t.endswith('.'):
        return False
    # Minimum instructional length
    words = t.split()
    if len(words) < 5 or len(t) < 25:
        return False
    return True


class VectorStore:
    def __init__(self, storage_path: Optional[str] = None):
        if storage_path is None:
            storage_path = os.path.join(os.path.dirname(__file__), "data", "vector_store.json")
        self.storage_path = storage_path
        os.makedirs(os.path.dirname(self.storage_path), exist_ok=True)
        
        # In-memory index: list of dicts with {id, subject, text, vector, neural_vector, metadata}
        self.documents: List[Dict[str, Any]] = []
        self._vocabulary: Dict[str, int] = {}
        self._idf: Dict[str, float] = {}
        self._subject_hashes: Dict[str, str] = {}
        self._last_search_info: Dict[str, Any] = {
            "retrieval_mode": "hybrid_neural_bm25" if is_neural_embedding_configured() else "lexical_bm25_tfidf",
            "neural_embeddings_enabled": is_neural_embedding_configured(),
        }
        self.load()
        if self.documents and is_neural_embedding_configured():
            self.ensure_neural_embeddings()

    def parse_pdf(self, pdf_bytes: bytes) -> str:
        """Extracts text from PDF bytes page-by-page."""
        if not PYPDF_AVAILABLE:
            raise ImportError("pypdf is not installed. Please install pypdf via 'pip install pypdf'.")
        
        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        pages_text = []
        for idx, page in enumerate(reader.pages):
            page_text = page.extract_text() or ""
            if page_text.strip():
                pages_text.append(page_text.strip())
        return "\n\n".join(pages_text)

    def chunk_text(self, text: str, max_chunk_chars: int = 500) -> List[str]:
        """
        Merges soft-wrapped PDF lines, filters headers/metadata, and keeps cohesive
        paragraphs intact instead of shattering multi-sentence rules into fragments.
        """
        raw_lines = text.strip().splitlines()
        bullet_start = re.compile(r'^(?:[\-\*\•]|\d+[\.\)])\s+')

        continuation_start = re.compile(
            r'^(?:they|it|this|these|those|he|she|however|otherwise|additionally|furthermore|moreover|also|in addition|consequently|therefore|meanwhile)\b',
            re.IGNORECASE,
        )

        # Step 1: Filter out headers/dividers and rejoin soft-wrapped PDF lines & continuations
        merged_blocks: List[str] = []
        for raw_line in raw_lines:
            line = raw_line.strip()
            if not line:
                # Blank line breaks paragraph continuity
                if merged_blocks and merged_blocks[-1] != "":
                    merged_blocks.append("")
                continue

            cleaned_preview = re.sub(r'^[\s\-\*\•\d\.\)\:]+', '', line).strip()
            # Drop obvious headers/dividers early before merging
            if re.match(r'^[=\-_*#~]{3,}$', line) or re.match(
                r'^(module|chapter|unit|section|part)\s+\d+[\s\:\-]', cleaned_preview, re.IGNORECASE
            ) or re.match(
                r'^(department of|faculty of|university of|course code|syllabus|curriculum|academic year)[\s\:\-]',
                cleaned_preview,
                re.IGNORECASE,
            ) or (cleaned_preview.endswith(':') and len(cleaned_preview.split()) < 15) or (
                cleaned_preview.isupper() and len(cleaned_preview.split()) <= 12 and not cleaned_preview.endswith('.')
            ):
                if merged_blocks and merged_blocks[-1] != "":
                    merged_blocks.append("")
                continue

            is_new_bullet = bool(bullet_start.match(line))
            prev = merged_blocks[-1] if merged_blocks else ""
            should_merge = False
            if prev != "" and not is_new_bullet and (len(prev) + 1 + len(line)) <= max_chunk_chars:
                if not re.search(r'[.!?]$', prev):
                    should_merge = True
                elif continuation_start.match(line) or len(prev) < 110 or len(line) < 110:
                    should_merge = True

            if should_merge:
                merged_blocks[-1] = f"{prev} {line}"
            else:
                merged_blocks.append(line)

        # Step 2: Keep cohesive paragraphs intact; only split oversized blocks (> max_chunk_chars)
        chunks: List[str] = []
        for block in merged_blocks:
            block = re.sub(r'^[\s\-\*\•\d\.\)\:]+', '', block).strip()
            if not block:
                continue
            if len(block) <= max_chunk_chars:
                if is_valid_chunk(block) and block not in chunks:
                    chunks.append(block)
                continue

            # Split large multi-topic paragraphs into ~350-500 char windows on sentence boundaries
            sentences = [
                re.sub(r'^[\s\-\*\•\d\.\)\:]+', '', s).strip()
                for s in re.split(r'(?<=[.!?])\s+', block)
                if s.strip()
            ]
            current = ""
            for s in sentences:
                candidate = f"{current} {s}".strip() if current else s
                if len(candidate) <= max_chunk_chars:
                    current = candidate
                else:
                    if current and is_valid_chunk(current) and current not in chunks:
                        chunks.append(current)
                    current = s
            if current and is_valid_chunk(current) and current not in chunks:
                chunks.append(current)

        return chunks if chunks else [c.strip() for c in raw_lines if is_valid_chunk(c)]

    def _tokenize(self, text: str) -> List[str]:
        """Alphanumeric unigram and bigram tokenization preserving syllabus codes and numbers."""
        words = re.findall(r'\b[a-zA-Z0-9]{2,}\b', text.lower())
        stopwords = {
            'the', 'and', 'for', 'that', 'this', 'with', 'from', 'have', 'were',
            'which', 'will', 'are', 'should', 'must', 'can', 'has', 'had', 'been',
            'into', 'then', 'them', 'they', 'what', 'when', 'where', 'who', 'how',
            'to', 'of', 'in', 'on', 'at', 'by', 'or', 'an', 'as', 'is', 'be'
        }
        filtered = [w for w in words if w not in stopwords]
        bigrams = [f"{filtered[i]}_{filtered[i+1]}" for i in range(len(filtered)-1)]
        return filtered + bigrams

    @staticmethod
    def _compute_text_hash(text: str) -> str:
        return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()

    def _compute_neural_batches(self, texts: List[str], batch_size: int = 50) -> Optional[List[List[float]]]:
        """Batch-embeds document chunks via Gemini Neural Embeddings API."""
        if not texts or not is_neural_embedding_configured():
            return None
        all_vecs: List[List[float]] = []
        for start in range(0, len(texts), batch_size):
            batch = texts[start:start + batch_size]
            vecs = embed_texts(batch, task_type="RETRIEVAL_DOCUMENT", output_dim=DEFAULT_EMBEDDING_DIM)
            if vecs is None or len(vecs) != len(batch):
                return None
            all_vecs.extend(vecs)
        return all_vecs

    def ensure_neural_embeddings(self, target_docs: Optional[List[Dict[str, Any]]] = None) -> int:
        """Backfills neural embeddings for any chunks missing them when Gemini API key is configured."""
        if not is_neural_embedding_configured():
            return 0
        docs_to_check = target_docs if target_docs is not None else self.documents
        missing_docs = [d for d in docs_to_check if not d.get("neural_vector")]
        if not missing_docs:
            return 0

        vecs = self._compute_neural_batches([d["text"] for d in missing_docs])
        if not vecs:
            return 0

        for doc, n_vec in zip(missing_docs, vecs):
            doc["neural_vector"] = n_vec
        self.save()
        print(f"[VectorStore] Backfilled {len(missing_docs)} neural embeddings ({len(vecs[0])}d).")
        return len(missing_docs)

    def _build_vocab_and_idf(self):
        """Builds vocabulary and inverse document frequency (IDF) weights across all stored chunks."""
        if not self.documents:
            self._vocabulary = {}
            self._idf = {}
            return

        doc_count = len(self.documents)
        df_count: Dict[str, int] = {}
        for doc in self.documents:
            tokens = set(self._tokenize(doc["text"]))
            for t in tokens:
                df_count[t] = df_count.get(t, 0) + 1

        self._vocabulary = {term: idx for idx, term in enumerate(df_count.keys())}
        self._idf = {
            term: float(np.log((1 + doc_count) / (1 + count)) + 1.0)
            for term, count in df_count.items()
        }

    def _embed(self, text: str) -> List[float]:
        """Computes sublinear L2-normalized TF-IDF dense embedding vector."""
        if not self._vocabulary:
            return []
        
        vec = np.zeros(len(self._vocabulary), dtype=np.float32)
        tokens = self._tokenize(text)
        if not tokens:
            return vec.tolist()

        tf: Dict[str, int] = {}
        for t in tokens:
            if t in self._vocabulary:
                tf[t] = tf.get(t, 0) + 1

        for term, count in tf.items():
            idx = self._vocabulary[term]
            sublinear_tf = 1.0 + np.log(count)
            vec[idx] = sublinear_tf * self._idf.get(term, 1.0)

        norm = np.linalg.norm(vec)
        if norm > 0:
            vec = vec / norm
        return vec.tolist()

    def add_document(self, subject: str, text: str, source_filename: str = "manual_entry", append: bool = False) -> int:
        """
        Chunks text, computes TF-IDF + Neural Embeddings, and saves to persistent store.
        Skips redundant re-indexing when content for a subject is unchanged.
        """
        text_hash = self._compute_text_hash(text)
        if not append and self._subject_hashes.get(subject) == text_hash:
            existing_subj_docs = [d for d in self.documents if d.get("subject") == subject]
            if existing_subj_docs:
                if is_neural_embedding_configured():
                    self.ensure_neural_embeddings(existing_subj_docs)
                return len(existing_subj_docs)

        chunks = self.chunk_text(text)
        if not chunks:
            return 0

        if not append:
            # Remove previous custom chunks for this specific subject to allow clean updates
            self.documents = [d for d in self.documents if d.get("subject") != subject]
            existing_texts = set()
        else:
            existing_texts = {d.get("text") for d in self.documents if d.get("subject") == subject}

        timestamp = datetime.utcnow().isoformat()
        new_docs: List[Dict[str, Any]] = []
        for i, chunk in enumerate(chunks):
            if chunk in existing_texts:
                continue
            existing_texts.add(chunk)
            doc_entry = {
                "id": f"{subject}_{i}_{int(datetime.utcnow().timestamp())}",
                "subject": subject,
                "text": chunk,
                "metadata": {
                    "source": source_filename,
                    "chunk_index": i,
                    "created_at": timestamp
                }
            }
            new_docs.append(doc_entry)

        if not new_docs:
            return 0

        # Compute neural embeddings for the newly added chunks (if Gemini key configured)
        neural_vecs = self._compute_neural_batches([d["text"] for d in new_docs])
        if neural_vecs:
            for d, n_vec in zip(new_docs, neural_vecs):
                d["neural_vector"] = n_vec

        self.documents.extend(new_docs)

        # Re-compute TF-IDF vocabulary, IDF, and lexical vectors across all documents
        self._build_vocab_and_idf()
        for doc in self.documents:
            doc["vector"] = self._embed(doc["text"])

        if not append:
            self._subject_hashes[subject] = text_hash
        else:
            self._subject_hashes.pop(subject, None)

        self.save()
        neural_tag = f", neural={len(neural_vecs[0])}d" if neural_vecs else ", neural=offline"
        print(f"[VectorStore] Indexed {len(new_docs)} chunks for '{subject}' (Source: {source_filename}, append={append}{neural_tag}).")
        return len(new_docs)

    def ingest_pdf(self, subject: str, pdf_bytes: bytes, filename: str = "curriculum.pdf", append: bool = False) -> Dict[str, Any]:
        """Full pipeline: PDF ingestion -> Text extraction -> Chunking -> Vector embedding -> Storage."""
        raw_text = self.parse_pdf(pdf_bytes)
        chunk_count = self.add_document(subject=subject, text=raw_text, source_filename=filename, append=append)
        return {
            "status": "success",
            "subject": subject,
            "filename": filename,
            "extracted_characters": len(raw_text),
            "chunks_indexed": chunk_count,
            "extracted_text": raw_text
        }

    @staticmethod
    def _min_max_norm(scores: List[float]) -> List[float]:
        if not scores:
            return []
        lo, hi = min(scores), max(scores)
        if hi - lo < 1e-9:
            return [1.0 if hi > 0 else 0.0 for _ in scores]
        return [(s - lo) / (hi - lo) for s in scores]

    def _compute_bm25_scores(self, query_text: str, docs: List[Dict[str, Any]], k1: float = 1.5, b: float = 0.75) -> List[float]:
        """Computes Okapi BM25 lexical relevance scores across `docs`."""
        q_tokens = self._tokenize(query_text)
        if not q_tokens or not docs:
            return [0.0] * len(docs)

        doc_tokens_list = [self._tokenize(d["text"]) for d in docs]
        n_docs = len(docs)
        avgdl = sum(len(t) for t in doc_tokens_list) / max(n_docs, 1)
        if avgdl <= 0:
            return [0.0] * len(docs)

        # Document frequency across subject subset
        df: Dict[str, int] = {}
        for tokens in doc_tokens_list:
            for term in set(tokens):
                df[term] = df.get(term, 0) + 1

        q_unique = list(dict.fromkeys(q_tokens))
        scores: List[float] = []
        for tokens in doc_tokens_list:
            dl = len(tokens)
            tf_map: Dict[str, int] = {}
            for t in tokens:
                tf_map[t] = tf_map.get(t, 0) + 1

            doc_score = 0.0
            for term in q_unique:
                tf = tf_map.get(term, 0)
                if tf == 0:
                    continue
                n_qi = df.get(term, 0)
                idf = float(np.log(((n_docs - n_qi + 0.5) / (n_qi + 0.5)) + 1.0))
                denom = tf + k1 * (1.0 - b + b * (dl / avgdl))
                doc_score += idf * ((tf * (k1 + 1.0)) / denom)
            scores.append(doc_score)
        return scores

    def get_last_search_info(self) -> Dict[str, Any]:
        """Returns hybrid retrieval diagnostics from the most recent search."""
        return dict(self._last_search_info)

    def search(
        self,
        subject: str,
        query_text: str,
        predicted_score: float = 75.0,
        top_k: int = 3,
        semantic_query: Optional[str] = None,
        semantic_weight: float = 0.60,
        keyword_weight: float = 0.40,
    ) -> List[str]:
        """
        True Hybrid Retrieval: combines Keyword Search (BM25 + TF-IDF Cosine)
        and Neural Semantic Search (Gemini Embeddings Cosine Similarity) via
        Reciprocal Rank Fusion (RRF) + Weighted Score Fusion + MMR Diversity.
        """
        subject_docs = [d for d in self.documents if d.get("subject") == subject]
        if not subject_docs:
            subject_docs = self.documents

        if not subject_docs:
            self._last_search_info = {"retrieval_mode": "empty", "neural_active": False}
            return []

        # Ensure chunks have neural embeddings if Gemini API key is configured
        if is_neural_embedding_configured():
            self.ensure_neural_embeddings(subject_docs)

        # 1. Keyword Signals: Okapi BM25 + Sublinear TF-IDF Cosine
        bm25_raw = self._compute_bm25_scores(query_text, subject_docs)
        bm25_norm = self._min_max_norm(bm25_raw)

        query_tfidf = np.array(self._embed(query_text), dtype=np.float32)
        tfidf_raw: List[float] = []
        tfidf_vecs: List[np.ndarray] = []
        for doc in subject_docs:
            dv = np.array(doc.get("vector") or [], dtype=np.float32)
            if len(query_tfidf) > 0 and len(dv) == len(query_tfidf) and np.linalg.norm(dv) > 0:
                tfidf_raw.append(float(np.dot(query_tfidf, dv)))
                tfidf_vecs.append(dv)
            else:
                tfidf_raw.append(0.0)
                tfidf_vecs.append(np.zeros(max(len(query_tfidf), 1), dtype=np.float32))
        tfidf_norm = self._min_max_norm(tfidf_raw)

        keyword_scores = [
            (0.65 * b) + (0.35 * t) for b, t in zip(bm25_norm, tfidf_norm)
        ]

        # 2. Neural Semantic Signal: Gemini Embeddings Cosine Similarity
        neural_query_vec = None
        if is_neural_embedding_configured() and any(d.get("neural_vector") for d in subject_docs):
            nq = embed_query(semantic_query or query_text, output_dim=DEFAULT_EMBEDDING_DIM)
            if nq:
                neural_query_vec = np.array(nq, dtype=np.float32)

        neural_raw: List[float] = [0.0] * len(subject_docs)
        neural_vecs: List[Optional[np.ndarray]] = [None] * len(subject_docs)
        neural_active = False

        if neural_query_vec is not None and np.linalg.norm(neural_query_vec) > 0:
            valid_neural = 0
            for i, doc in enumerate(subject_docs):
                nv_list = doc.get("neural_vector")
                if nv_list and len(nv_list) == len(neural_query_vec):
                    nv = np.array(nv_list, dtype=np.float32)
                    if np.linalg.norm(nv) > 0:
                        neural_raw[i] = float(np.dot(neural_query_vec, nv))
                        neural_vecs[i] = nv
                        valid_neural += 1
            neural_active = valid_neural > 0

        neural_norm = self._min_max_norm(neural_raw) if neural_active else [0.0] * len(subject_docs)

        # 3. Hybrid Fusion: Reciprocal Rank Fusion (RRF, k=60) + Weighted Linear Fusion
        kw_order = sorted(range(len(subject_docs)), key=lambda i: keyword_scores[i], reverse=True)
        kw_rank = {idx: rank + 1 for rank, idx in enumerate(kw_order)}

        if neural_active:
            sem_order = sorted(range(len(subject_docs)), key=lambda i: neural_raw[i], reverse=True)
            sem_rank = {idx: rank + 1 for rank, idx in enumerate(sem_order)}
            rrf_k = 60.0
            rrf_raw = [
                (semantic_weight / (rrf_k + sem_rank[i])) + (keyword_weight / (rrf_k + kw_rank[i]))
                for i in range(len(subject_docs))
            ]
            rrf_norm = self._min_max_norm(rrf_raw)
            hybrid_scores = [
                0.50 * rrf_norm[i] + 0.50 * ((semantic_weight * neural_norm[i]) + (keyword_weight * keyword_scores[i]))
                for i in range(len(subject_docs))
            ]
            retrieval_mode = "hybrid_neural_bm25_rrf"
        else:
            hybrid_scores = keyword_scores
            retrieval_mode = "lexical_bm25_tfidf"

        # Assemble candidates with representation vector for MMR diversity
        candidates = []
        for i, doc in enumerate(subject_docs):
            mmr_vec = neural_vecs[i] if (neural_active and neural_vecs[i] is not None) else tfidf_vecs[i]
            candidates.append((
                hybrid_scores[i],
                doc["text"],
                mmr_vec,
                neural_raw[i],
                keyword_scores[i],
            ))

        candidates.sort(key=lambda x: x[0], reverse=True)

        consistent = [c for c in candidates if self._is_consistent_with_score(c[1], predicted_score)]
        pool = consistent if len(consistent) >= top_k else candidates

        # 4. MMR greedy selection (lambda=0.7 relevance, 0.3 diversity)
        selected_texts: List[str] = []
        selected_vecs: List[np.ndarray] = []
        selected_debug: List[Dict[str, Any]] = []
        remaining = list(pool)

        while remaining and len(selected_texts) < top_k:
            if not selected_vecs:
                best = remaining.pop(0)
            else:
                best_idx = 0
                best_mmr = float("-inf")
                for idx, (h_sim, text, vec, _, _) in enumerate(remaining):
                    max_dup_sim = max(
                        float(np.dot(vec, sv)) if len(vec) == len(sv) and len(vec) > 0 else 0.0
                        for sv in selected_vecs
                    )
                    mmr_score = (0.7 * h_sim) - (0.3 * max_dup_sim)
                    if max_dup_sim > 0.72:
                        mmr_score -= 0.4
                    if mmr_score > best_mmr:
                        best_mmr = mmr_score
                        best_idx = idx
                best = remaining.pop(best_idx)

            if best[1] not in selected_texts:
                selected_texts.append(best[1])
                selected_vecs.append(best[2])
                selected_debug.append({
                    "hybrid_score": round(best[0], 4),
                    "neural_cosine": round(best[3], 4),
                    "keyword_score": round(best[4], 4),
                    "preview": best[1][:80],
                })

        self._last_search_info = {
            "retrieval_mode": retrieval_mode,
            "neural_active": neural_active,
            "embedding_status": get_last_embedding_status(),
            "candidates_evaluated": len(subject_docs),
            "weights": {"semantic": semantic_weight, "keyword": keyword_weight},
            "selected_matches": selected_debug,
        }
        return selected_texts

    def _is_consistent_with_score(self, chunk: str, score: float) -> bool:
        lower = chunk.lower()
        if score >= 75.0:
            remedial_markers = [
                'low academic exam', 'remedial makeup', 'underperforming',
                'score below 60', 'below 60 percent', 'predicted to score below 60',
                'remedial foundation', 'severe academic deficit'
            ]
            if any(m in lower for m in remedial_markers):
                return False
        elif score < 60.0:
            advanced_markers = [
                'exceeding 80 percent', 'high-performing honors', 'advanced honors',
                'accelerated high-scoring'
            ]
            if any(m in lower for m in advanced_markers):
                return False
        return True

    def save(self):
        """Persists the hybrid vector store (TF-IDF + neural embeddings) to disk as compact JSON."""
        data = {
            "version": "2.0",
            "updated_at": datetime.utcnow().isoformat(),
            "subject_hashes": self._subject_hashes,
            "vocabulary": self._vocabulary,
            "idf": self._idf,
            "documents": self.documents
        }
        with open(self.storage_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))

    def load(self):
        """Loads persistent vectors, hashes, and vocabulary from disk if present."""
        if os.path.exists(self.storage_path):
            try:
                with open(self.storage_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self._vocabulary = data.get("vocabulary", {})
                    self._idf = data.get("idf", {})
                    self._subject_hashes = data.get("subject_hashes", {})
                    self.documents = data.get("documents", [])
                print(f"[VectorStore] Loaded {len(self.documents)} vectors from {self.storage_path}.")
            except Exception as e:
                print(f"[VectorStore] Notice loading vector store: {e}")
                self.documents = []


# Singleton instance for app-wide use
vector_store = VectorStore()

