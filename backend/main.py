# pyrefly: ignore [missing-import]
import os
from concurrent.futures import ThreadPoolExecutor
import joblib
import numpy as np
# pyrefly: ignore [missing-import]
from fastapi import FastAPI, HTTPException, Request, File, UploadFile, Form, Header, Query
from fastapi.responses import JSONResponse
# pyrefly: ignore [missing-import]
from fastapi.middleware.cors import CORSMiddleware
# pyrefly: ignore [missing-import]
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field
from recommendation_engine import generate_recommendations
from rag_engine import index_document_text, parse_pdf_bytes, _SUBJECT_CHUNKS, _normalize_subject
from vector_store import vector_store
from llm_engine import is_gemini_configured, get_last_llm_status, chat_about_recommendations
from embedding_engine import is_neural_embedding_configured, get_last_embedding_status
from quiz_engine import quiz_engine

# Firebase Admin Imports
try:
    import firebase_admin
    from firebase_admin import credentials, firestore, auth as firebase_auth
    FIREBASE_AVAILABLE = True
except ImportError:
    FIREBASE_AVAILABLE = False

app = FastAPI(
    title="EduPredict AI - Student Performance Backend API",
    description="Machine Learning API for predicting student exam scores and offering recommendations.",
    version="1.0.0"
)

# Enable CORS for Flutter & Web Frontends
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Load Trained Model & Canonical Preprocessor
MODEL_PATH = os.path.join(os.path.dirname(__file__), "student_prediction_model.pkl")
model = None
model_error = None

try:
    from preprocessor import EduPredictPreprocessor, train_fallback_model_from_csv
    preprocessor = EduPredictPreprocessor()
    print("Preprocessor initialized successfully in FastAPI Backend.")
except Exception as e:
    preprocessor = None
    train_fallback_model_from_csv = None
    print(f"Preprocessor notice: {e}")

try:
    model = joblib.load(MODEL_PATH)
    print("Model loaded successfully in FastAPI Backend.")
except Exception as e:
    model_error = str(e)
    print(f"Error loading model from {MODEL_PATH}: {e}")
    if train_fallback_model_from_csv is not None:
        candidate_csvs = [
            os.path.join(os.path.dirname(__file__), "..", "dataset", "StudentPerformanceFactors.csv"),
            os.path.join(os.path.dirname(__file__), "dataset", "StudentPerformanceFactors.csv"),
            os.path.join(os.path.dirname(__file__), "StudentPerformanceFactors.csv"),
        ]
        for csv_path in candidate_csvs:
            if os.path.exists(csv_path):
                try:
                    print(f"Retraining compatible ML model from {csv_path}...")
                    model = train_fallback_model_from_csv(csv_path, MODEL_PATH)
                    model_error = None
                    print("Fallback ML model trained and loaded successfully.")
                    break
                except Exception as train_err:
                    model_error = f"load={e} | retrain={train_err}"
                    print(f"Fallback training failed: {train_err}")

# Initialize Firebase Admin SDK
db = None
SERVICE_KEY_PATH = os.path.join(os.path.dirname(__file__), "serviceAccountKey.json")
FIREBASE_ENV_JSON = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON")

if FIREBASE_AVAILABLE:
    try:
        if FIREBASE_ENV_JSON:
            import json
            cred_dict = json.loads(FIREBASE_ENV_JSON)
            cred = credentials.Certificate(cred_dict)
            firebase_admin.initialize_app(cred)
            db = firestore.client()
            print("Firebase Admin initialized from ENV JSON successfully.")
        elif os.path.exists(SERVICE_KEY_PATH):
            cred = credentials.Certificate(SERVICE_KEY_PATH)
            firebase_admin.initialize_app(cred)
            db = firestore.client()
            print("Firebase Admin initialized from local file successfully.")
    except Exception as e:
        print(f"Error initializing Firebase Admin: {e}")


def load_firestore_guidelines():
    if db is not None:
        try:
            docs = db.collection("subject_guidelines").stream()
            count = 0
            for doc in docs:
                data = doc.to_dict()
                subj = data.get("subject") or doc.id
                text = data.get("text") or data.get("textContent")
                if subj and text and text.strip():
                    index_document_text(subj, text, append=False)
                    count += 1
            if count > 0:
                print(f"Loaded {count} custom subject guidelines from Firestore into RAG engine successfully.")
        except Exception as e:
            print(f"Firestore guidelines load notice: {e}")

load_firestore_guidelines()


# Define Pydantic Schema for Direct Prediction API
class StudentInput(BaseModel):
    Subject: str = Field("Data Structures & Algorithms", description="Subject name (DSA, AI, Cloud)")
    Grade_Level: int = Field(3, ge=1, le=12, description="Student grade level (1-12)")
    Current_Semester: int = Field(6, ge=1, le=8, description="Current semester (1-8)")
    Age: int = Field(20, ge=10, le=40, description="Age of student")
    Previous_Scores_Semester_Wise: float = Field(75.0, ge=0.0, le=100.0, description="Average score in previous semester")
    Class_Participation_Score: float = Field(8.0, ge=0.0, le=10.0, description="Class participation score (0-10)")
    Hours_Studied: float = Field(15.0, ge=0.0, le=100.0, description="Hours studied per week")
    Attendance: float = Field(85.0, ge=0.0, le=100.0, description="Attendance percentage (0-100%)")
    Parental_Involvement: int = Field(2, ge=0, le=3, description="Parental involvement level (0=Low, 1=Med, 2=High)")
    Access_to_Resources: int = Field(2, ge=0, le=3, description="Resource access level (0=Low, 1=Med, 2=High)")
    Extracurricular_Activities: int = Field(1, ge=0, le=1, description="Extracurricular participation (0=No, 1=Yes)")
    Sleep_Hours: float = Field(7.0, ge=0.0, le=24.0, description="Average sleep hours per night")
    Previous_Scores: float = Field(75.0, ge=0.0, le=100.0, description="Overall previous score")
    Motivation_Level: int = Field(2, ge=0, le=3, description="Motivation level (0=Low, 1=Med, 2=High)")
    Internet_Access: int = Field(1, ge=0, le=1, description="Internet access (0=No, 1=Yes)")
    Tutoring_Sessions: int = Field(1, ge=0, le=10, description="Tutoring sessions per month")
    Family_Income: int = Field(1, ge=0, le=3, description="Family income category")
    Teacher_Quality: int = Field(2, ge=0, le=3, description="Teacher quality index")
    School_Type: int = Field(0, ge=0, le=1, description="School type (0=Public, 1=Private)")
    Peer_Influence: int = Field(1, ge=0, le=2, description="Peer influence score")
    Physical_Activity: float = Field(3.0, ge=0.0, le=20.0, description="Physical activity hours per week")
    Learning_Disabilities: int = Field(0, ge=0, le=1, description="Learning disability status (0=No, 1=Yes)")
    Parental_Education_Level: int = Field(2, ge=0, le=4, description="Parental education level index")
    Distance_from_Home: int = Field(1, ge=0, le=3, description="Distance from home category")
    Gender: int = Field(1, ge=0, le=1, description="Gender (0=Female, 1=Male)")


FEATURE_ORDER = [
    "Grade_Level", "Current_Semester", "Age", "Previous_Scores_Semester_Wise",
    "Class_Participation_Score", "Hours_Studied", "Attendance", "Parental_Involvement",
    "Access_to_Resources", "Extracurricular_Activities", "Sleep_Hours", "Previous_Scores",
    "Motivation_Level", "Internet_Access", "Tutoring_Sessions", "Family_Income",
    "Teacher_Quality", "School_Type", "Peer_Influence", "Physical_Activity",
    "Learning_Disabilities", "Parental_Education_Level", "Distance_from_Home", "Gender"
]

DEFAULT_FEATURE_VALUES = {
    "Grade_Level": 3, "Current_Semester": 6, "Age": 20, "Previous_Scores_Semester_Wise": 75.0,
    "Class_Participation_Score": 8.0, "Hours_Studied": 15.0, "Attendance": 85.0, "Parental_Involvement": 2,
    "Access_to_Resources": 2, "Extracurricular_Activities": 1, "Sleep_Hours": 7.0, "Previous_Scores": 75.0,
    "Motivation_Level": 2, "Internet_Access": 1, "Tutoring_Sessions": 1, "Family_Income": 1,
    "Teacher_Quality": 2, "School_Type": 0, "Peer_Influence": 1, "Physical_Activity": 3.0,
    "Learning_Disabilities": 0, "Parental_Education_Level": 2, "Distance_from_Home": 1, "Gender": 1
}

SUBJECT_LIST = ["Data Structures & Algorithms", "Artificial Intelligence", "Cloud Computing"]


@app.get("/")
def root():
    return {
        "status": "online",
        "message": "EduPredict AI Backend API Running Successfully",
        "model_loaded": model is not None,
        "model_error": model_error,
        "preprocessor_loaded": preprocessor is not None,
        "firebase_connected": db is not None,
        "llm_synthesis_enabled": is_gemini_configured(),
        "neural_embeddings_enabled": is_neural_embedding_configured(),
        "supported_subjects": SUBJECT_LIST
    }


@app.post("/predict")
def predict_exam_score(student: StudentInput):
    if model is None:
        raise HTTPException(status_code=500, detail="ML Model is not loaded on server.")
    
    load_firestore_guidelines()
    student_dict = student.model_dump()
    subject = student_dict.get("Subject", "Data Structures & Algorithms")
    if preprocessor is not None:
        feature_vector = preprocessor.transform_single(student_dict, from_api_codes=True)
    else:
        feature_vector = np.array([[student_dict[feature] for feature in FEATURE_ORDER]])
    
    predicted_score = float(model.predict(feature_vector)[0])
    predicted_score = round(max(0.0, min(100.0, predicted_score)), 2)
    
    recommendations = generate_recommendations(student_dict, predicted_score, subject=subject)
    
    return {
        "subject": subject,
        "predicted_exam_score": predicted_score,
        "recommendations": recommendations,
        "llm_status": get_last_llm_status(),
        "retrieval_info": vector_store.get_last_search_info(),
        "student_summary": {
            "attendance": student_dict["Attendance"],
            "hours_studied": student_dict["Hours_Studied"],
            "previous_semester_score": student_dict["Previous_Scores_Semester_Wise"]
        }
    }


def deep_merge(dict1: dict, dict2: dict) -> dict:
    """Recursively merges dict2 into dict1 without overwriting nested dictionaries."""
    result = dict(dict1)
    for k, v in dict2.items():
        if k in result and isinstance(result[k], dict) and isinstance(v, dict):
            result[k] = deep_merge(result[k], v)
        else:
            result[k] = v
    return result


@app.post("/sync-prediction/{student_id}")
def sync_student_prediction(student_id: str, payload: dict = None):
    if model is None:
        raise HTTPException(status_code=500, detail="ML Model is not loaded.")
    
    load_firestore_guidelines()
    data = {}
    if db is not None:
        try:
            doc_ref = db.collection("student_records").document(student_id)
            doc = doc_ref.get()
            if doc.exists:
                data = doc.to_dict()
        except Exception as e:
            print(f"Firestore read error in sync: {e}")

    # Deep-merge with client payload if provided so nested subjectRecords/studentInputs are never overwritten
    if payload:
        data = deep_merge(data, payload)
        # If client supplied custom subject guidelines in payload, index them immediately
        if "subjectGuidelines" in payload:
            for subj_name, g_text in payload["subjectGuidelines"].items():
                if g_text and isinstance(g_text, str) and g_text.strip():
                    index_document_text(subj_name, g_text.strip(), append=False)

    student_inputs = data.get("studentInputs") or {}
    teacher_inputs = data.get("teacherInputs") or {}
    subject_records = data.get("subjectRecords") or {}

    # Student demographic features apply across all subjects
    demographic_keys = [
        "Age", "Gender", "Family_Income", "Parental_Involvement",
        "Parental_Education_Level", "Learning_Disabilities",
        "Access_to_Resources", "Internet_Access", "School_Type", "Distance_from_Home"
    ]
    demographic_features = {
        k: student_inputs[k] for k in demographic_keys if k in student_inputs
    }

    subject_evals = []

    for subj in SUBJECT_LIST:
        subj_data = subject_records.get(subj) or {}
        subj_student_inputs = subj_data.get("studentInputs") or {}
        subj_teacher_inputs = subj_data.get("teacherInputs") or {}

        # Strictly isolated subject data: default baseline + demographics + specific subject inputs
        full_data = {
            **DEFAULT_FEATURE_VALUES,
            **demographic_features,
            **subj_student_inputs,
            **subj_teacher_inputs
        }

        # Ensure Previous_Scores stays synced with Previous_Scores_Semester_Wise
        if "Previous_Scores_Semester_Wise" in full_data:
            full_data["Previous_Scores"] = full_data["Previous_Scores_Semester_Wise"]

        if preprocessor is not None:
            feature_vector = preprocessor.transform_single(full_data, from_api_codes=True)
        else:
            feature_vector = np.array([[full_data[feature] for feature in FEATURE_ORDER]])

        score = round(max(0.0, min(100.0, float(model.predict(feature_vector)[0]))), 2)
        print(f"[ML Prediction] Student={student_id} Subj='{subj}' Predicted={score} | "
              f"Att={full_data.get('Attendance')} StudyHrs={full_data.get('Hours_Studied')} "
              f"PrevScore={full_data.get('Previous_Scores_Semester_Wise')} "
              f"Participation={full_data.get('Class_Participation_Score')} "
              f"Age={full_data.get('Age')} Resources={full_data.get('Access_to_Resources')} "
              f"Income={full_data.get('Family_Income')} Disability={full_data.get('Learning_Disabilities')}")
        subject_evals.append((subj, full_data, score))

    # Run RAG + Gemini LLM synthesis in parallel across subjects to minimize latency
    predictions = {}
    with ThreadPoolExecutor(max_workers=len(subject_evals) or 1) as executor:
        futures = {
            executor.submit(generate_recommendations, full_data, score, subj): (subj, full_data, score)
            for subj, full_data, score in subject_evals
        }
        for future, (subj, full_data, score) in futures.items():
            recs = future.result()
            predictions[subj] = {
                "predictedExamScore": score,
                "recommendations": recs,
                "attendance": full_data.get("Attendance", 85.0),
                "hoursStudied": full_data.get("Hours_Studied", 15.0),
                "previousScore": full_data.get("Previous_Scores_Semester_Wise", 75.0)
            }
    
    primary_pred = predictions.get("Data Structures & Algorithms", list(predictions.values())[0])

    prediction_payload = {
        "predictedExamScore": primary_pred["predictedExamScore"],
        "recommendations": primary_pred["recommendations"],
        "subjectPredictions": predictions,
    }
    
    if db is not None:
        try:
            doc_ref = db.collection("student_records").document(student_id)
            doc_ref.update({
                "prediction": {
                    **prediction_payload,
                    "lastUpdated": firestore.SERVER_TIMESTAMP
                }
            })
        except Exception as e:
            print(f"Firestore update error in sync: {e}")
    
    return {
        "status": "success",
        "student_id": student_id,
        "prediction": prediction_payload
    }


@app.post("/upload-guidelines/{subject}")
async def upload_subject_guidelines(
    subject: str,
    request: Request
):
    content = ""
    try:
        content_type = request.headers.get("content-type", "")
        if "application/json" in content_type:
            body = await request.json()
            content = body.get("text_content") or body.get("textContent") or body.get("text") or ""
        else:
            body_bytes = await request.body()
            body_str = body_bytes.decode("utf-8", errors="ignore")
            import urllib.parse
            parsed = urllib.parse.parse_qs(body_str)
            if "text_content" in parsed:
                content = parsed["text_content"][0]
            elif "textContent" in parsed:
                content = parsed["textContent"][0]
            elif "text" in parsed:
                content = parsed["text"][0]
            else:
                content = body_str
    except Exception as e:
        print(f"Error parsing uploaded guidelines: {e}")

    if not content or not content.strip():
        raise HTTPException(status_code=400, detail="No valid text or document content provided.")

    index_document_text(subject, content.strip(), append=False)

    if db is not None:
        try:
            db.collection("subject_guidelines").document(subject).set({
                "subject": subject,
                "text": content.strip(),
                "lastUpdated": firestore.SERVER_TIMESTAMP
            }, merge=True)
        except Exception as e:
            print(f"Firestore guideline save error: {e}")

    return {
        "status": "success",
        "subject": subject,
        "message": f"Successfully indexed curriculum guidelines for {subject} into Vector Store."
    }


@app.post("/upload-guidelines-pdf")
async def upload_guidelines_pdf(
    subject: str = Form("Data Structures & Algorithms"),
    append: bool = Form(False),
    file: UploadFile = File(...)
):
    """
    RAG Pipeline: PDF Ingestion -> Text Extraction -> Header/Divider Filtering ->
    Semantic Dense Embeddings -> Persistent Vector Storage.
    """
    filename = file.filename or "curriculum.pdf"
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Invalid file format. Please upload a .pdf document.")

    try:
        pdf_bytes = await file.read()
        if not pdf_bytes:
            raise HTTPException(status_code=400, detail="Uploaded PDF file is empty.")

        norm_subj = _normalize_subject(subject)

        # Ingest PDF into Vector Store once (extracts text, chunks, embeds, persists)
        ingest_result = vector_store.ingest_pdf(
            subject=norm_subj,
            pdf_bytes=pdf_bytes,
            filename=filename,
            append=append
        )

        extracted_text = ingest_result.pop("extracted_text", "").strip()
        if not extracted_text or ingest_result.get("chunks_indexed", 0) == 0:
            raise HTTPException(
                status_code=400,
                detail="No valid readable guidelines found in the PDF. Ensure the PDF contains selectable text (not scanned images)."
            )

        # Sync in-memory RAG chunk cache without duplicating VectorStore indexing
        index_document_text(norm_subj, extracted_text, append=append, sync_vector_store=False)

        if db is not None:
            try:
                doc_ref = db.collection("subject_guidelines").document(subject)
                saved_text = extracted_text
                if append:
                    existing_doc = doc_ref.get()
                    if existing_doc.exists:
                        old_text = (existing_doc.to_dict() or {}).get("text", "").strip()
                        if old_text:
                            saved_text = f"{old_text}\n\n{extracted_text}"
                doc_ref.set({
                    "subject": subject,
                    "text": saved_text,
                    "textContent": saved_text,
                    "filename": filename,
                    "chunksCount": ingest_result.get("chunks_indexed", 0),
                    "lastUpdated": firestore.SERVER_TIMESTAMP
                }, merge=True)
            except Exception as e:
                print(f"Firestore PDF guideline save notice: {e}")

        return {
            "status": "success",
            "message": f"Successfully ingested and indexed PDF guidelines for '{subject}'.",
            "extracted_text": extracted_text,
            "ingestion": ingest_result
        }
    except HTTPException:
        raise
    except Exception as e:
        print(f"PDF upload processing error: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to process and index PDF: {str(e)}")


@app.get("/vector-store/status")
def get_vector_store_status():
    """Returns hybrid vector database status, neural embedding metrics, and indexed subjects."""
    indexed_subjects = list(set(d.get("subject") for d in vector_store.documents if d.get("subject")))
    neural_docs = [d for d in vector_store.documents if d.get("neural_vector")]
    neural_dims = len(neural_docs[0]["neural_vector"]) if neural_docs else 0
    return {
        "status": "online",
        "engine": "Hybrid Retrieval (Gemini Neural Embeddings + BM25/TF-IDF + RRF + MMR) + Gemini LLM Synthesis",
        "llm_synthesis_enabled": is_gemini_configured(),
        "neural_embeddings_enabled": is_neural_embedding_configured(),
        "neural_indexed_vectors": len(neural_docs),
        "neural_dimensions": neural_dims,
        "last_embedding_status": get_last_embedding_status(),
        "last_llm_status": get_last_llm_status(),
        "last_retrieval_info": vector_store.get_last_search_info(),
        "total_indexed_vectors": len(vector_store.documents),
        "vocabulary_dimensions": len(vector_store._vocabulary),
        "indexed_subjects": indexed_subjects,
        "storage_file": os.path.basename(vector_store.storage_path)
    }


class ChatTurn(BaseModel):
    role: str = Field(..., description="'user' or 'assistant'")
    content: str = Field(..., description="Message content")


class ChatRequest(BaseModel):
    student_id: Optional[str] = None
    subject: str = Field("Data Structures & Algorithms", description="Subject being discussed")
    message: str = Field(..., description="Student question or follow-up message")
    predicted_score: Optional[float] = None
    recommendations: List[str] = Field(default_factory=list)
    student_data: Dict[str, Any] = Field(default_factory=dict)
    history: List[ChatTurn] = Field(default_factory=list)
    subjectGuidelines: Optional[Dict[str, str]] = None


@app.post("/chat")
def chat_with_mentor(req: ChatRequest):
    """
    Conversational RAG + Gemini AI Mentor endpoint.
    Allows students to ask follow-up questions about their predicted score,
    recommendations, study plan, and university syllabus policies.
    """
    msg = (req.message or "").strip()
    if not msg:
        raise HTTPException(status_code=400, detail="Chat message cannot be empty.")

    load_firestore_guidelines()
    if req.subjectGuidelines:
        for subj_name, g_text in req.subjectGuidelines.items():
            if g_text and isinstance(g_text, str) and g_text.strip():
                index_document_text(subj_name, g_text.strip(), append=False)

    norm_subj = _normalize_subject(req.subject)
    merged_student_data = {**DEFAULT_FEATURE_VALUES, **(req.student_data or {})}
    score = float(req.predicted_score) if req.predicted_score is not None else 75.0
    active_recs = list(req.recommendations or [])

    # Hydrate from Firestore student_records if student_id is supplied & Firebase Admin is connected
    if req.student_id and db is not None:
        try:
            doc = db.collection("student_records").document(req.student_id).get()
            if doc.exists:
                doc_data = doc.to_dict() or {}
                subj_rec = (doc_data.get("subjectRecords") or {}).get(norm_subj) or {}
                merged_student_data = {
                    **DEFAULT_FEATURE_VALUES,
                    **(doc_data.get("studentInputs") or {}),
                    **(doc_data.get("teacherInputs") or {}),
                    **(subj_rec.get("studentInputs") or {}),
                    **(subj_rec.get("teacherInputs") or {}),
                    **(req.student_data or {}),
                }
                subj_pred = ((doc_data.get("prediction") or {}).get("subjectPredictions") or {}).get(norm_subj) or {}
                if req.predicted_score is None and subj_pred.get("predictedExamScore") is not None:
                    score = float(subj_pred["predictedExamScore"])
                if not active_recs and subj_pred.get("recommendations"):
                    active_recs = list(subj_pred["recommendations"])
        except Exception as e:
            print(f"Firestore read error in /chat: {e}")

    # Hybrid RAG lookup tailored to the student's follow-up question
    semantic_query = (
        f"Student question about {norm_subj} (predicted exam score {score:.1f}%): {msg}. "
        "Provide relevant university curriculum rules, syllabus topics, lab policies, or study support."
    )
    retrieved_chunks = vector_store.search(
        subject=norm_subj,
        query_text=f"{msg} {norm_subj}",
        predicted_score=score,
        top_k=4,
        semantic_query=semantic_query,
    )

    history_dicts = [{"role": t.role, "content": t.content} for t in req.history]
    chat_result = chat_about_recommendations(
        subject=norm_subj,
        message=msg,
        student_data=merged_student_data,
        predicted_score=score,
        current_recommendations=active_recs,
        retrieved_chunks=retrieved_chunks,
        history=history_dicts,
    )

    return {
        "status": "success",
        "subject": norm_subj,
        "reply": chat_result["reply"],
        "llm_used": chat_result["llm_used"],
        "llm_status": chat_result["llm_status"],
        "retrieved_context": retrieved_chunks,
        "retrieval_info": vector_store.get_last_search_info(),
    }


class QuizSubmissionRequest(BaseModel):
    student_id: Optional[str] = None
    answers: Dict[str, str] = Field(..., description="Map of question_id ('q1'..'q10') to 'A'|'B'|'C'|'D'")


def _resolve_student_id(
    student_id_param: Optional[str],
    authorization: Optional[str],
) -> str:
    """
    Resolves and enforces student identity ownership.
    If Firebase Admin is active and a Bearer ID token is provided, verifies UID ownership.
    """
    token_uid: Optional[str] = None
    if authorization and authorization.lower().startswith("bearer ") and FIREBASE_AVAILABLE and db is not None:
        token = authorization.split(" ", 1)[1].strip()
        if token:
            try:
                decoded = firebase_auth.verify_id_token(token)
                token_uid = decoded.get("uid")
            except Exception:
                raise HTTPException(status_code=401, detail="Invalid or expired authentication token.")

    req_uid = (student_id_param or "").strip()
    if token_uid:
        if req_uid and req_uid != token_uid:
            raise HTTPException(status_code=403, detail="Access denied: cannot access another student's quiz records.")
        return token_uid

    if not req_uid:
        raise HTTPException(status_code=400, detail="student_id is required.")
    return req_uid


@app.get("/quizzes/subjects")
def get_quiz_subjects_status(
    student_id: Optional[str] = Query(None),
    subjects: Optional[str] = Query(None, description="Comma-separated subject list override"),
    authorization: Optional[str] = Header(None),
):
    """Returns subject-wise weekly quiz availability and previous-week performance alerts."""
    resolved_uid = _resolve_student_id(student_id, authorization)
    load_firestore_guidelines()
    subj_list = [s.strip() for s in subjects.split(",") if s.strip()] if subjects else None
    return quiz_engine.get_subjects_overview(student_id=resolved_uid, subjects=subj_list, db=db)


@app.get("/quizzes/history")
def get_quiz_history(
    student_id: Optional[str] = Query(None),
    subject_id: Optional[str] = Query(None),
    authorization: Optional[str] = Header(None),
):
    """Returns chronological weekly quiz history strictly for the authenticated student."""
    resolved_uid = _resolve_student_id(student_id, authorization)
    return quiz_engine.get_student_history(student_id=resolved_uid, subject=subject_id, db=db)


@app.get("/quizzes/{subject_id}/weekly")
def get_weekly_quiz(
    subject_id: str,
    student_id: Optional[str] = Query(None),
    authorization: Optional[str] = Header(None),
):
    """Returns the current Monday-to-Sunday weekly quiz (10 MCQs, correct answers stripped)."""
    resolved_uid = _resolve_student_id(student_id, authorization)
    load_firestore_guidelines()
    return quiz_engine.get_weekly_quiz_for_student(
        subject=subject_id,
        student_id=resolved_uid,
        db=db,
    )


@app.post("/quizzes/{quiz_id}/submit")
def submit_weekly_quiz(
    quiz_id: str,
    payload: QuizSubmissionRequest,
    authorization: Optional[str] = Header(None),
):
    """Validates and grades a student's quiz submission strictly on the backend."""
    resolved_uid = _resolve_student_id(payload.student_id, authorization)
    status_code, body = quiz_engine.submit_quiz(
        quiz_id=quiz_id,
        student_id=resolved_uid,
        answers=payload.answers,
        db=db,
    )
    if status_code != 200:
        return JSONResponse(status_code=status_code, content=body)
    return {"status": "success", "result": body}


@app.get("/quizzes/{subject_id}/previous-result")
def get_previous_week_quiz_result(
    subject_id: str,
    student_id: Optional[str] = Query(None),
    authorization: Optional[str] = Header(None),
):
    """Returns the student's previous-week performance alert and week-before comparison for a subject."""
    resolved_uid = _resolve_student_id(student_id, authorization)
    return quiz_engine.get_previous_week_alert(
        subject=subject_id,
        student_id=resolved_uid,
        db=db,
    )


@app.get("/get-guidelines/{subject}")
def get_subject_guidelines(subject: str):
    chunks = _SUBJECT_CHUNKS.get(subject, [])
    return {
        "subject": subject,
        "chunks": chunks
    }