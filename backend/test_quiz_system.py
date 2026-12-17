"""
Comprehensive tests for EduPredict AI Weekly Subject-Wise Quiz System:
- Monday-to-Sunday weekly scheduling & duplicate quiz prevention
- Multi-subject 10-question MCQ generation (curated & mocked Gemini)
- Stripping correct answers from pre-submission payload
- Server-side grading & Poor (0-4) / Good (5-7) / Excellent (8-10) categorization
- Duplicate submission blocking (HTTP 409)
- Previous-week performance alerts (completed + comparison, missed, and hidden when no history)
- Quiz history retention, subject filtering, and per-student isolation
"""

import os
import sys
import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(__file__))

from fastapi.testclient import TestClient
import quiz_engine as qe
import main


class WeeklyQuizSystemTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.store_path = os.path.join(self.tmp_dir.name, "test_quiz_store.json")
        self.engine = qe.QuizEngine(storage_path=self.store_path)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_monday_to_sunday_weekly_schedule(self):
        # 2026-12-14 is Monday; 2026-12-20 is Sunday; 2026-12-21 is next Monday
        mon = qe.get_week_window(date(2026, 12, 14))
        wed = qe.get_week_window(date(2026, 12, 16))
        sun = qe.get_week_window(date(2026, 12, 20))
        next_mon = qe.get_week_window(date(2026, 12, 21))

        self.assertEqual(mon["week_start"], "2026-12-14")
        self.assertEqual(mon["week_end"], "2026-12-20")
        self.assertEqual(mon["week_id"], wed["week_id"])
        self.assertEqual(mon["week_id"], sun["week_id"])
        self.assertNotEqual(sun["week_id"], next_mon["week_id"])
        self.assertEqual(next_mon["previous_week_id"], mon["week_id"])

    def test_multi_subject_generation_and_no_duplicates(self):
        subjects = [
            "Data Structures & Algorithms",
            "Artificial Intelligence",
            "Cloud Computing",
            "Database Management Systems",
        ]
        ref = date(2026, 12, 17)
        for subj in subjects:
            q1 = self.engine.get_or_create_weekly_quiz(subj, ref_date=ref, allow_llm=False)
            q2 = self.engine.get_or_create_weekly_quiz(subj, ref_date=ref, allow_llm=False)
            self.assertEqual(q1["quiz_id"], q2["quiz_id"])
            self.assertEqual(len(q1["questions"]), 10)
            for q in q1["questions"]:
                self.assertEqual(set(q["options"].keys()), {"A", "B", "C", "D"})
                self.assertIn(q["correct_option"], {"A", "B", "C", "D"})

            # Sanitized student view must never leak correct_option
            safe = self.engine.get_weekly_quiz_for_student(subj, "stu_1", ref_date=ref)
            self.assertFalse(safe["already_submitted"])
            self.assertEqual(len(safe["quiz"]["questions"]), 10)
            for sq in safe["quiz"]["questions"]:
                self.assertNotIn("correct_option", sq)
                self.assertNotIn("explanation", sq)

        # Confirm different week generates a distinct quiz ID and question rotation
        next_week_quiz = self.engine.get_or_create_weekly_quiz(
            "Data Structures & Algorithms",
            ref_date=date(2026, 12, 24),
            allow_llm=False,
        )
        curr_week_quiz = self.engine.get_or_create_weekly_quiz(
            "Data Structures & Algorithms",
            ref_date=ref,
            allow_llm=False,
        )
        self.assertNotEqual(curr_week_quiz["quiz_id"], next_week_quiz["quiz_id"])

    def _build_answers_for_score(self, quiz_id: str, target_score: int) -> dict:
        quiz = self.engine.quizzes[quiz_id]
        answers = {}
        for idx, q in enumerate(quiz["questions"]):
            correct = q["correct_option"]
            if idx < target_score:
                answers[q["id"]] = correct
            else:
                wrong = next(opt for opt in ("A", "B", "C", "D") if opt != correct)
                answers[q["id"]] = wrong
        return answers

    def test_scoring_categories_and_duplicate_prevention(self):
        ref = date(2026, 12, 17)
        q_dsa = self.engine.get_or_create_weekly_quiz("Data Structures & Algorithms", ref_date=ref, allow_llm=False)
        q_ai = self.engine.get_or_create_weekly_quiz("Artificial Intelligence", ref_date=ref, allow_llm=False)
        q_cloud = self.engine.get_or_create_weekly_quiz("Cloud Computing", ref_date=ref, allow_llm=False)

        # Poor: 3/10
        code, res_poor = self.engine.submit_quiz(
            q_dsa["quiz_id"], "stu_poor", self._build_answers_for_score(q_dsa["quiz_id"], 3)
        )
        self.assertEqual(code, 200)
        self.assertEqual(res_poor["score"], 3)
        self.assertEqual(res_poor["percentage"], 30.0)
        self.assertEqual(res_poor["category"], "Poor")
        self.assertGreater(len(res_poor["weak_topics"]), 0)

        # Duplicate submission must be rejected with 409
        dup_code, dup_body = self.engine.submit_quiz(
            q_dsa["quiz_id"], "stu_poor", self._build_answers_for_score(q_dsa["quiz_id"], 10)
        )
        self.assertEqual(dup_code, 409)
        self.assertEqual(dup_body["existing_result"]["score"], 3)

        # Good: 6/10
        code, res_good = self.engine.submit_quiz(
            q_ai["quiz_id"], "stu_good", self._build_answers_for_score(q_ai["quiz_id"], 6)
        )
        self.assertEqual(code, 200)
        self.assertEqual(res_good["score"], 6)
        self.assertEqual(res_good["category"], "Good")

        # Excellent: 9/10
        code, res_exc = self.engine.submit_quiz(
            q_cloud["quiz_id"], "stu_exc", self._build_answers_for_score(q_cloud["quiz_id"], 9)
        )
        self.assertEqual(code, 200)
        self.assertEqual(res_exc["score"], 9)
        self.assertEqual(res_exc["percentage"], 90.0)
        self.assertEqual(res_exc["category"], "Excellent")

    def test_previous_week_alerts_and_history_persistence(self):
        week_minus_2 = date(2026, 12, 3)   # Two weeks ago
        week_minus_1 = date(2026, 12, 10)  # Last week
        week_curr = date(2026, 12, 17)     # Current week

        # Brand new student with no prior quizzes: alert MUST NOT be shown
        empty_alert = self.engine.get_previous_week_alert("Data Structures & Algorithms", "new_stu", ref_date=week_curr)
        self.assertFalse(empty_alert["has_alert"])
        self.assertEqual(empty_alert["status"], "no_previous_result")

        # Create quizzes for week_minus_2 and week_minus_1
        q_w2 = self.engine.get_or_create_weekly_quiz("Data Structures & Algorithms", ref_date=week_minus_2, allow_llm=False)
        q_w1 = self.engine.get_or_create_weekly_quiz("Data Structures & Algorithms", ref_date=week_minus_1, allow_llm=False)

        # Student submits 4/10 (Poor) in W-2 and 8/10 (Excellent) in W-1
        self.engine.submit_quiz(
            q_w2["quiz_id"], "stu_trend", self._build_answers_for_score(q_w2["quiz_id"], 4),
            submitted_at_override=datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc),
        )
        self.engine.submit_quiz(
            q_w1["quiz_id"], "stu_trend", self._build_answers_for_score(q_w1["quiz_id"], 8),
            submitted_at_override=datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc),
        )

        # Previous-week alert in current week must show 8/10 Excellent + +4 comparison vs W-2!
        alert = self.engine.get_previous_week_alert("Data Structures & Algorithms", "stu_trend", ref_date=week_curr)
        self.assertTrue(alert["has_alert"])
        self.assertEqual(alert["status"], "completed")
        self.assertEqual(alert["previous_score"], 8)
        self.assertEqual(alert["category"], "Excellent")
        self.assertIsNotNone(alert["comparison"])
        self.assertEqual(alert["comparison"]["score_delta"], 4)
        self.assertEqual(alert["comparison"]["trend"], "improved")

        # Student who missed last week's quiz (since quiz existed for W-1) sees missed alert
        missed_alert = self.engine.get_previous_week_alert("Data Structures & Algorithms", "stu_missed", ref_date=week_curr)
        self.assertTrue(missed_alert["has_alert"])
        self.assertEqual(missed_alert["status"], "missed")

        # History persistence & strict student isolation
        hist_trend = self.engine.get_student_history("stu_trend")
        self.assertEqual(hist_trend["total_attempts"], 2)
        self.assertEqual(hist_trend["category_counts"]["Excellent"], 1)
        self.assertEqual(hist_trend["category_counts"]["Poor"], 1)

        hist_other = self.engine.get_student_history("stu_missed")
        self.assertEqual(hist_other["total_attempts"], 0)

    def test_gemini_generation_mock(self):
        mock_questions = {
            "questions": [
                {
                    "question": f"Sample AI Question {i + 1} about neural networks?",
                    "topic": "Neural Networks",
                    "option_a": f"Choice A {i}",
                    "option_b": f"Choice B {i}",
                    "option_c": f"Choice C {i}",
                    "option_d": f"Choice D {i}",
                    "correct_option": "B",
                    "explanation": "Explanation B.",
                }
                for i in range(10)
            ]
        }
        with patch.object(qe, "is_gemini_configured", return_value=True), \
             patch.object(qe, "_post_to_gemini_with_fallback", return_value=json.dumps(mock_questions)):
            quiz = self.engine.get_or_create_weekly_quiz(
                "Artificial Intelligence",
                ref_date=date(2026, 12, 17),
                allow_llm=True,
            )
            self.assertEqual(quiz["generated_by"], "gemini_rag")
            self.assertEqual(len(quiz["questions"]), 10)
            self.assertEqual(quiz["questions"][0]["correct_option"], "B")

    def test_fastapi_endpoints_end_to_end(self):
        with patch.object(main, "quiz_engine", self.engine), \
             patch.object(main, "db", None):
            client = TestClient(main.app)

            # 1. Subjects overview
            r_subj = client.get("/quizzes/subjects", params={"student_id": "api_stu"})
            self.assertEqual(r_subj.status_code, 200)
            self.assertGreaterEqual(len(r_subj.json()["subjects"]), 3)

            # 2. Fetch weekly quiz (no correct answers exposed)
            r_quiz = client.get("/quizzes/dsa/weekly", params={"student_id": "api_stu"})
            self.assertEqual(r_quiz.status_code, 200)
            q_payload = r_quiz.json()
            self.assertFalse(q_payload["already_submitted"])
            quiz_id = q_payload["quiz"]["quiz_id"]
            self.assertEqual(len(q_payload["quiz"]["questions"]), 10)
            self.assertNotIn("correct_option", q_payload["quiz"]["questions"][0])

            # 3. Submit answers (score 7 -> Good)
            answers = self._build_answers_for_score(quiz_id, 7)
            r_sub = client.post(
                f"/quizzes/{quiz_id}/submit",
                json={"student_id": "api_stu", "answers": answers},
            )
            self.assertEqual(r_sub.status_code, 200)
            res_data = r_sub.json()["result"]
            self.assertEqual(res_data["score"], 7)
            self.assertEqual(res_data["category"], "Good")

            # 4. Duplicate submit blocked with 409
            r_dup = client.post(
                f"/quizzes/{quiz_id}/submit",
                json={"student_id": "api_stu", "answers": answers},
            )
            self.assertEqual(r_dup.status_code, 409)

            # 5. History contains the submitted attempt; another student sees 0
            r_hist = client.get("/quizzes/history", params={"student_id": "api_stu"})
            self.assertEqual(r_hist.status_code, 200)
            self.assertEqual(r_hist.json()["total_attempts"], 1)

            r_other_hist = client.get("/quizzes/history", params={"student_id": "other_stu"})
            self.assertEqual(r_other_hist.status_code, 200)
            self.assertEqual(r_other_hist.json()["total_attempts"], 0)

            # 6. Previous result endpoint responds cleanly
            r_prev = client.get("/quizzes/dsa/previous-result", params={"student_id": "api_stu"})
            self.assertEqual(r_prev.status_code, 200)
            self.assertFalse(r_prev.json()["has_alert"])

            # 7. Existing ML prediction endpoint remains intact
            r_pred = client.post("/predict", json={"Subject": "Data Structures & Algorithms"})
            self.assertEqual(r_pred.status_code, 200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
