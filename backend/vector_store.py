"""
EduPredict AI - Persistent Vector Store & PDF Ingestion Engine
Handles:
1. PDF document parsing and text extraction using pypdf.
2. Intelligent chunking with metadata header filtering and chunk overlaps.
3. Dense vector embeddings (L2-normalized semantic feature vectors).
4. Persistent on-disk vector storage with subject isolation and cosine similarity retrieval.
"""

import os
import io
import re
import json
import numpy as np
from datetime import datetime
from typing import List, Dict, Any, Optional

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
        
        # In-memory index: list of dicts with {id, subject, text, vector, metadata}
        self.documents: List[Dict[str, Any]] = []
        self._vocabulary: Dict[str, int] = {}
        self._idf: Dict[str, float] = {}
        self.load()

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
        """Basic alphanumeric unigram and bigram tokenization."""
        words = re.findall(r'\b[a-zA-Z]{3,}\b', text.lower())
        # Filter common stopwords
        stopwords = {
            'the', 'and', 'for', 'that', 'this', 'with', 'from', 'have', 'were',
            'which', 'will', 'are', 'should', 'must', 'can', 'has', 'had', 'been',
            'into', 'then', 'them', 'they', 'what', 'when', 'where', 'who', 'how'
        }
        filtered = [w for w in words if w not in stopwords]
        bigrams = [f"{filtered[i]}_{filtered[i+1]}" for i in range(len(filtered)-1)]
        return filtered + bigrams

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
        Chunks text, indexes vectors, and saves to persistent store.
        Replaces existing custom chunks for this subject unless append=True.
        """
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
        added_count = 0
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
            self.documents.append(doc_entry)
            added_count += 1

        # Re-compute vocabulary, IDF, and update embeddings for all documents
        self._build_vocab_and_idf()
        for doc in self.documents:
            doc["vector"] = self._embed(doc["text"])

        self.save()
        print(f"[VectorStore] Indexed {added_count} chunks for '{subject}' (Source: {source_filename}, append={append}).")
        return added_count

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

    def search(self, subject: str, query_text: str, predicted_score: float = 75.0, top_k: int = 3) -> List[str]:
        """
        Cosine similarity search with Maximal Marginal Relevance (MMR) diversity
        so returned recommendations cover distinct topics rather than fragments of one point.
        """
        subject_docs = [d for d in self.documents if d.get("subject") == subject]
        if not subject_docs:
            # Fallback to any documents if subject has none
            subject_docs = self.documents

        if not subject_docs:
            return []

        query_vec = np.array(self._embed(query_text), dtype=np.float32)
        if len(query_vec) == 0 or np.linalg.norm(query_vec) == 0:
            return [d["text"] for d in subject_docs[:top_k]]

        candidates = []
        for doc in subject_docs:
            doc_vec = np.array(doc.get("vector") or [], dtype=np.float32)
            if len(doc_vec) == len(query_vec) and np.linalg.norm(doc_vec) > 0:
                similarity = float(np.dot(query_vec, doc_vec))
            else:
                similarity = 0.0
                doc_vec = np.zeros_like(query_vec)
            candidates.append((similarity, doc["text"], doc_vec))

        # Sort descending by query cosine similarity
        candidates.sort(key=lambda x: x[0], reverse=True)

        consistent = [c for c in candidates if self._is_consistent_with_score(c[1], predicted_score)]
        pool = consistent if len(consistent) >= top_k else candidates

        # MMR greedy selection (lambda=0.7 relevance, 0.3 diversity) + duplicate suppression
        selected_texts: List[str] = []
        selected_vecs: List[np.ndarray] = []
        remaining = list(pool)

        while remaining and len(selected_texts) < top_k:
            if not selected_vecs:
                best = remaining.pop(0)
            else:
                best_idx = 0
                best_mmr = float("-inf")
                for idx, (q_sim, text, vec) in enumerate(remaining):
                    max_dup_sim = max(float(np.dot(vec, sv)) for sv in selected_vecs)
                    # Penalize near-duplicate chunks heavily
                    mmr_score = (0.7 * q_sim) - (0.3 * max_dup_sim)
                    if max_dup_sim > 0.65:
                        mmr_score -= 0.5
                    if mmr_score > best_mmr:
                        best_mmr = mmr_score
                        best_idx = idx
                best = remaining.pop(best_idx)

            if best[1] not in selected_texts:
                selected_texts.append(best[1])
                selected_vecs.append(best[2])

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
        """Persists the vector store to disk as JSON."""
        data = {
            "version": "1.0",
            "updated_at": datetime.utcnow().isoformat(),
            "vocabulary": self._vocabulary,
            "idf": self._idf,
            "documents": self.documents
        }
        with open(self.storage_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def load(self):
        """Loads persistent vectors and vocabulary from disk if present."""
        if os.path.exists(self.storage_path):
            try:
                with open(self.storage_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self._vocabulary = data.get("vocabulary", {})
                    self._idf = data.get("idf", {})
                    self.documents = data.get("documents", [])
                print(f"[VectorStore] Loaded {len(self.documents)} vectors from {self.storage_path}.")
            except Exception as e:
                print(f"[VectorStore] Notice loading vector store: {e}")
                self.documents = []


# Singleton instance for app-wide use
vector_store = VectorStore()

