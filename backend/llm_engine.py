"""
EduPredict AI - Gemini LLM Synthesis Engine for RAG Recommendations
Synthesizes retrieved university guideline chunks and student ML metrics
into distinct, non-redundant, actionable student recommendations.
"""

import os
import json
from typing import List, Optional

try:
    import httpx
    HTTPX_AVAILABLE = True
except ImportError:
    HTTPX_AVAILABLE = False


GEMINI_ENDPOINT_TEMPLATE = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)
GEMINI_MODELS_LIST_URL = "https://generativelanguage.googleapis.com/v1beta/models"

_LAST_LLM_STATUS = {"active": False, "model": None, "detail": "not_invoked"}
_CACHED_WORKING_MODEL: Optional[str] = None


def _discover_available_models(client: "httpx.Client", api_key: str) -> List[str]:
    """Queries Gemini ListModels API to find active text-generation Flash/Gemini models for this API key."""
    try:
        res = client.get(GEMINI_MODELS_LIST_URL, headers={"x-goog-api-key": api_key})
        if res.status_code != 200:
            return []
        models = res.json().get("models") or []
        valid_names: List[str] = []
        excluded = ("embedding", "aqa", "imagen", "veo", "tts", "audio", "robotics", "image")
        for m in models:
            methods = m.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            raw_name = (m.get("name") or "").removeprefix("models/").strip()
            if not raw_name or any(bad in raw_name.lower() for bad in excluded):
                continue
            valid_names.append(raw_name)

        # Prioritize fast Flash models first
        flash_models = [n for n in valid_names if "flash" in n.lower()]
        other_models = [n for n in valid_names if "flash" not in n.lower()]
        return flash_models + other_models
    except Exception:
        return []


def get_last_llm_status() -> dict:
    """Returns diagnostic status of the most recent Gemini synthesis call."""
    return dict(_LAST_LLM_STATUS)


def is_gemini_configured() -> bool:
    """Returns True if a Gemini API key is available in environment variables."""
    return bool((os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip())


def _format_student_context(subject: str, student_data: dict, predicted_score: float) -> str:
    """Builds a concise, readable summary of the student's academic and demographic metrics."""
    attendance = student_data.get("Attendance", student_data.get("attendance", 85.0))
    hours = student_data.get("Hours_Studied", student_data.get("hoursStudied", 15.0))
    prev_score = student_data.get("Previous_Scores_Semester_Wise", student_data.get("previousScore", 75.0))
    participation = student_data.get("Class_Participation_Score", 8.0)
    tutoring = student_data.get("Tutoring_Sessions", 1)
    resources_code = student_data.get("Access_to_Resources", 2)
    disability_code = student_data.get("Learning_Disabilities", 0)
    income_code = student_data.get("Family_Income", 1)

    resources_label = {0: "Low (Limited)", 1: "Medium", 2: "High"}.get(int(resources_code or 0), "Medium")
    disability_label = "Yes" if int(disability_code or 0) == 1 else "No"
    income_label = {0: "Low", 1: "Medium", 2: "High"}.get(int(income_code or 1), "Medium")

    if predicted_score < 60:
        tier = "At-Risk (Needs Foundational Recovery)"
    elif predicted_score < 75:
        tier = "Developing (Needs Structured Mastery)"
    else:
        tier = "High-Performing / On Track"

    return (
        f"Subject: {subject}\n"
        f"Predicted Final Exam Score: {predicted_score:.2f}% ({tier})\n"
        f"Attendance: {attendance}%\n"
        f"Weekly Study Hours: {hours} hrs/week\n"
        f"Previous Semester Score: {prev_score}%\n"
        f"Class Participation Score: {participation}/10\n"
        f"Tutoring Sessions: {tutoring}/month\n"
        f"Access to Educational Resources: {resources_label}\n"
        f"Learning Disabilities: {disability_label}\n"
        f"Family Income Bracket: {income_label}"
    )


def synthesize_recommendations_with_gemini(
    subject: str,
    student_data: dict,
    predicted_score: float,
    retrieved_chunks: List[str],
    num_recommendations: int = 3,
    timeout_seconds: float = 18.0,
) -> Optional[List[str]]:
    """
    Calls Gemini API with retrieved RAG chunks and student metrics to generate
    `num_recommendations` distinct, non-overlapping recommendations.
    Returns None if API key is unset or call fails so caller can fall back safely.
    """
    global _LAST_LLM_STATUS, _CACHED_WORKING_MODEL
    api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    if not api_key:
        _LAST_LLM_STATUS = {"active": False, "model": None, "detail": "missing_api_key"}
        return None
    if not HTTPX_AVAILABLE:
        _LAST_LLM_STATUS = {"active": False, "model": None, "detail": "httpx_unavailable"}
        return None
    if not retrieved_chunks:
        _LAST_LLM_STATUS = {"active": False, "model": None, "detail": "no_retrieved_chunks"}
        return None

    student_summary = _format_student_context(subject, student_data, predicted_score)
    context_block = "\n".join(
        f"[Guideline {i + 1}] {chunk}" for i, chunk in enumerate(retrieved_chunks)
    )

    prompt = (
        "You are an academic advisor AI for EduPredict AI.\n"
        "Using ONLY the retrieved university curriculum guidelines below and the student's profile, "
        f"produce exactly {num_recommendations} distinct, practical recommendations tailored to this student.\n\n"
        "STRICT RULES:\n"
        "1. Each of the 3 recommendations MUST address a different focus area "
        "(e.g., attendance/lab policy, study routine/syllabus topics, and resource/learning support). "
        "NEVER split a single guideline into multiple recommendations or repeat the same idea.\n"
        "2. Ground all syllabus topics and policies strictly in the provided guidelines; do NOT invent policies.\n"
        "3. Respect the student's score tier: never suggest low-score remedial makeup work to a high scorer (>=75%), "
        "and never suggest advanced honors/competitive contests to a struggling student (<60%).\n"
        "4. Write each recommendation as 1 to 2 clear, direct, actionable sentences addressed to the student (no bullet markers or numbering).\n\n"
        f"STUDENT PROFILE:\n{student_summary}\n\n"
        f"RETRIEVED UNIVERSITY GUIDELINES:\n{context_block}"
    )

    configured_model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    candidate_models: List[str] = []
    for m in [_CACHED_WORKING_MODEL, configured_model, "gemini-flash-latest", "gemini-2.5-flash-lite", "gemini-2.0-flash"]:
        if m and m not in candidate_models:
            candidate_models.append(m)

    discovered_already = False
    current_model: Optional[str] = None
    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            idx = 0
            while idx < len(candidate_models):
                model_name = candidate_models[idx]
                current_model = model_name
                idx += 1

                gen_config = {
                    "temperature": 0.2,
                    "maxOutputTokens": 1024,
                    "responseMimeType": "application/json",
                    "responseSchema": {
                        "type": "OBJECT",
                        "properties": {
                            "recommendations": {
                                "type": "ARRAY",
                                "items": {"type": "STRING"},
                            }
                        },
                        "required": ["recommendations"],
                    },
                }
                if "2.5-flash" in model_name:
                    gen_config["thinkingConfig"] = {"thinkingBudget": 0}

                payload = {
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": gen_config,
                }

                url = GEMINI_ENDPOINT_TEMPLATE.format(model=model_name)
                response = client.post(
                    url,
                    headers={
                        "Content-Type": "application/json",
                        "x-goog-api-key": api_key,
                    },
                    json=payload,
                )

                if response.status_code == 404:
                    _LAST_LLM_STATUS = {"active": False, "model": model_name, "detail": "http_404"}
                    if not discovered_already:
                        discovered_already = True
                        for dm in _discover_available_models(client, api_key):
                            if dm not in candidate_models:
                                candidate_models.append(dm)
                    continue

                if response.status_code != 200:
                    err_snippet = response.text[:250]
                    _LAST_LLM_STATUS = {
                        "active": False,
                        "model": model_name,
                        "detail": f"http_{response.status_code}: {err_snippet}",
                    }
                    print(f"[LLM Engine] Gemini API error {response.status_code}: {err_snippet}")
                    return None

                data = response.json()
                candidates = data.get("candidates") or []
                if not candidates:
                    _LAST_LLM_STATUS = {"active": False, "model": model_name, "detail": "empty_candidates"}
                    return None

                parts = (candidates[0].get("content") or {}).get("parts") or []
                if not parts:
                    _LAST_LLM_STATUS = {"active": False, "model": model_name, "detail": "empty_parts"}
                    return None

                raw_text = parts[0].get("text", "").strip()
                if not raw_text:
                    _LAST_LLM_STATUS = {"active": False, "model": model_name, "detail": "empty_text"}
                    return None

                if raw_text.startswith("```"):
                    raw_text = raw_text.strip("`").removeprefix("json").strip()

                parsed = json.loads(raw_text)
                recs = parsed.get("recommendations") if isinstance(parsed, dict) else None
                if not isinstance(recs, list):
                    _LAST_LLM_STATUS = {"active": False, "model": model_name, "detail": "invalid_json_shape"}
                    return None

                cleaned: List[str] = []
                for r in recs:
                    if isinstance(r, str):
                        text = r.strip()
                        if text and text not in cleaned:
                            cleaned.append(text)

                if cleaned:
                    _CACHED_WORKING_MODEL = model_name
                    _LAST_LLM_STATUS = {"active": True, "model": model_name, "detail": "ok"}
                    return cleaned[:num_recommendations]

                _LAST_LLM_STATUS = {"active": False, "model": model_name, "detail": "empty_cleaned_list"}
                return None
    except Exception as e:
        _LAST_LLM_STATUS = {"active": False, "model": current_model or _CACHED_WORKING_MODEL, "detail": f"exception: {e}"}
        print(f"[LLM Engine] Gemini synthesis error ({current_model}): {e}")
        return None

    return None
