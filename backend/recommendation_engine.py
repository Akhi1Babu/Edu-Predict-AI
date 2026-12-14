from rag_engine import retrieve_university_guidelines
from llm_engine import synthesize_recommendations_with_gemini


def generate_recommendations(data: dict, predicted_score: float, subject: str = "General") -> list[str]:
    """
    RAG + Gemini Synthesis Pipeline:
    1. Retrieves top-5 diverse, score-consistent university guidelines via VectorStore.
    2. Passes retrieved guidelines + student metrics to Gemini API to synthesize 3 distinct,
       non-redundant, personalized recommendations.
    3. Gracefully falls back to deduplicated top-3 RAG chunks if Gemini API is unconfigured or unavailable.
    """
    cleaned_chunks = []

    try:
        rag_guidelines = retrieve_university_guidelines(subject, data, predicted_score, top_k=5)
        if rag_guidelines:
            for item in rag_guidelines:
                clean_item = (
                    item.replace("🎓 UNIVERSITY GUIDELINE:", "")
                    .replace("🎓", "")
                    .replace("DSA FOCUS:", "")
                    .replace("AI FOCUS:", "")
                    .replace("CLOUD FOCUS:", "")
                    .strip()
                )
                if clean_item and clean_item not in cleaned_chunks:
                    cleaned_chunks.append(clean_item)
    except Exception as e:
        print(f"RAG retrieval error in recommendations: {e}")

    # Synthesize cohesive, non-overlapping recommendations via Gemini LLM when configured
    if cleaned_chunks:
        llm_recs = synthesize_recommendations_with_gemini(
            subject=subject,
            student_data=data,
            predicted_score=predicted_score,
            retrieved_chunks=cleaned_chunks,
            num_recommendations=3,
        )
        if llm_recs:
            return llm_recs

    # Fallback to diverse top-3 RAG chunks if LLM key is not set or call failed
    recommendations = cleaned_chunks[:3]

    # Final safety fallback if index is completely empty
    if not recommendations:
        if predicted_score < 70.0:
            recommendations.append(
                f"Review foundational concepts, attend departmental remedial sessions, and complete practice assignments for {subject}."
            )
        else:
            recommendations.append(
                f"Maintain strong performance in {subject} by practicing core algorithms and advanced problem sets."
            )

    return recommendations


