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


def _post_to_gemini_with_fallback(
    contents: List[dict],
    generation_config: dict,
    system_instruction: Optional[str] = None,
    timeout_seconds: float = 18.0,
) -> Optional[str]:
    """
    Posts a request to Gemini Flash models with automatic discovery and failover
    across transient 404/429/500/503/504 errors or per-model timeouts.
    """
    global _LAST_LLM_STATUS, _CACHED_WORKING_MODEL
    api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    if not api_key:
        _LAST_LLM_STATUS = {"active": False, "model": None, "detail": "missing_api_key"}
        return None
    if not HTTPX_AVAILABLE:
        _LAST_LLM_STATUS = {"active": False, "model": None, "detail": "httpx_unavailable"}
        return None

    configured_model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    candidate_models: List[str] = []
    for m in [
        _CACHED_WORKING_MODEL,
        configured_model,
        "gemini-2.5-flash-lite",
        "gemini-2.5-flash",
        "gemini-flash-latest",
        "gemini-2.0-flash",
    ]:
        if m and m not in candidate_models:
            candidate_models.append(m)

    discovered_already = False
    retryable_statuses = {404, 429, 500, 502, 503, 504}

    with httpx.Client(timeout=timeout_seconds) as client:
        idx = 0
        while idx < len(candidate_models):
            model_name = candidate_models[idx]
            idx += 1

            gen_cfg = dict(generation_config)
            if "2.5-flash" in model_name:
                gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}
            else:
                gen_cfg.pop("thinkingConfig", None)

            payload: dict = {
                "contents": contents,
                "generationConfig": gen_cfg,
            }
            if system_instruction:
                payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

            url = GEMINI_ENDPOINT_TEMPLATE.format(model=model_name)
            try:
                response = client.post(
                    url,
                    headers={
                        "Content-Type": "application/json",
                        "x-goog-api-key": api_key,
                    },
                    json=payload,
                )
            except Exception as req_err:
                _LAST_LLM_STATUS = {
                    "active": False,
                    "model": model_name,
                    "detail": f"exception: {req_err}",
                }
                print(f"[LLM Engine] Request exception ({model_name}): {req_err}")
                continue

            if response.status_code in retryable_statuses:
                err_snippet = response.text[:250]
                _LAST_LLM_STATUS = {
                    "active": False,
                    "model": model_name,
                    "detail": f"http_{response.status_code}: {err_snippet}",
                }
                print(f"[LLM Engine] Model '{model_name}' returned {response.status_code}; trying next Flash model.")
                if not discovered_already:
                    discovered_already = True
                    for dm in _discover_available_models(client, api_key):
                        if dm not in candidate_models and "pro" not in dm.lower():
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
                continue

            parts = (candidates[0].get("content") or {}).get("parts") or []
            if not parts:
                _LAST_LLM_STATUS = {"active": False, "model": model_name, "detail": "empty_parts"}
                continue

            raw_text = (parts[0].get("text") or "").strip()
            if not raw_text:
                _LAST_LLM_STATUS = {"active": False, "model": model_name, "detail": "empty_text"}
                continue

            _CACHED_WORKING_MODEL = model_name
            _LAST_LLM_STATUS = {"active": True, "model": model_name, "detail": "ok"}
            return raw_text

    return None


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
    global _LAST_LLM_STATUS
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

    raw_text = _post_to_gemini_with_fallback(
        contents=[{"parts": [{"text": prompt}]}],
        generation_config=gen_config,
        timeout_seconds=timeout_seconds,
    )
    if not raw_text:
        return None

    try:
        if raw_text.startswith("```"):
            raw_text = raw_text.strip("`").removeprefix("json").strip()
        parsed = json.loads(raw_text)
        recs = parsed.get("recommendations") if isinstance(parsed, dict) else None
        if not isinstance(recs, list):
            _LAST_LLM_STATUS = {**_LAST_LLM_STATUS, "active": False, "detail": "invalid_json_shape"}
            return None

        cleaned: List[str] = []
        for r in recs:
            if isinstance(r, str):
                text = r.strip()
                if text and text not in cleaned:
                    cleaned.append(text)
        return cleaned[:num_recommendations] if cleaned else None
    except Exception as e:
        _LAST_LLM_STATUS = {**_LAST_LLM_STATUS, "active": False, "detail": f"json_parse_error: {e}"}
        return None


def chat_about_recommendations(
    subject: str,
    message: str,
    student_data: dict,
    predicted_score: float,
    current_recommendations: List[str],
    retrieved_chunks: List[str],
    history: Optional[List[dict]] = None,
    timeout_seconds: float = 20.0,
) -> dict:
    """
    Multi-turn conversational academic mentor grounded in the student's metrics,
    displayed recommendations, and hybrid-retrieved university curriculum guidelines.
    Always returns a helpful reply (with safe grounded fallback if LLM is unavailable).
    """
    student_summary = _format_student_context(subject, student_data, predicted_score)
    recs_block = "\n".join(
        f"{i + 1}. {r}" for i, r in enumerate(current_recommendations)
    ) or "None generated yet."
    guidelines_block = "\n".join(
        f"- {chunk}" for chunk in retrieved_chunks
    ) or "No extra guidelines retrieved."

    system_instruction = (
        "You are EduPredict AI's friendly, practical Student Academic Mentor.\n"
        "You are chatting with a student who wants help understanding or acting upon their AI score prediction and personalized recommendations.\n\n"
        "RULES:\n"
        "1. Reference the student's actual metrics, displayed recommendations, and the retrieved university syllabus guidelines below.\n"
        "2. Keep answers clear, supportive, concrete, and concise (use short bullet points when creating a study schedule or step-by-step plan).\n"
        "3. Never fabricate official university penalties or policies not present in the guidelines.\n"
        "4. Respect the student's performance tier (do not push remedial makeup rules onto high-scoring >=75% students, and encourage foundational steps for at-risk students).\n\n"
        f"STUDENT PROFILE:\n{student_summary}\n\n"
        f"STUDENT'S CURRENT RECOMMENDATIONS:\n{recs_block}\n\n"
        f"RELEVANT UNIVERSITY SYLLABUS & POLICY CHUNKS:\n{guidelines_block}"
    )

    contents: List[dict] = []
    if history:
        for turn in history[-8:]:
            role_raw = str(turn.get("role", "user")).lower()
            text = str(turn.get("content", "")).strip()
            if not text:
                continue
            gemini_role = "model" if role_raw in ("assistant", "model", "ai") else "user"
            contents.append({"role": gemini_role, "parts": [{"text": text}]})

    contents.append({"role": "user", "parts": [{"text": message.strip()}]})

    raw_reply = _post_to_gemini_with_fallback(
        contents=contents,
        generation_config={"temperature": 0.4, "maxOutputTokens": 650},
        system_instruction=system_instruction,
        timeout_seconds=timeout_seconds,
    )

    if raw_reply:
        return {
            "reply": raw_reply,
            "llm_used": True,
            "llm_status": get_last_llm_status(),
        }

    # Safe grounded fallback using hybrid-retrieved chunks + current recommendations
    fallback_lines = [
        f"Based on your {subject} profile (Predicted Score: {predicted_score:.1f}%):"
    ]
    if retrieved_chunks:
        fallback_lines.append("\nRelevant university guidance for your question:")
        for c in retrieved_chunks[:2]:
            fallback_lines.append(f"• {c}")
    if current_recommendations:
        fallback_lines.append("\nYour active focus areas:")
        for r in current_recommendations[:2]:
            fallback_lines.append(f"• {r}")
    return {
        "reply": "\n".join(fallback_lines),
        "llm_used": False,
        "llm_status": get_last_llm_status(),
    }
