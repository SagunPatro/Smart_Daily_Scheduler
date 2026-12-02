import os
import unittest
import uuid

if not os.getenv("JWT_SECRET_KEY"):
    os.environ["JWT_SECRET_KEY"] = "test-secret-key-12345678901234567890"

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
from main import app
from models import User, UserPreference
from scheduler import (
    generate_schedule,
    STRICT_INPUT_ORDER,
    INTELLIGENT_REORDERING,
)


class TestTaskOrderingPolicy(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=self.engine)
        Session = sessionmaker(bind=self.engine)
        self.db = Session()

        self.user = User(
            username=f"order_user_{uuid.uuid4().hex[:8]}",
            email=f"order_{uuid.uuid4().hex[:8]}@example.com",
            hashed_password="hashed_pw_test"
        )
        self.db.add(self.user)
        self.db.commit()
        self.db.refresh(self.user)

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(bind=self.engine)

    @staticmethod
    def _task_titles(result):
        return [
            b["title"]
            for b in result["schedule"]
            if b["category"] in ("task", "meal", "fixed_task")
        ]

    # 1. Strict mode preserves the original task order
    def test_01_strict_mode_preserves_original_task_order(self):
        tasks = [
            {"task_name": "Study", "duration": 30, "is_fixed": False},
            {"task_name": "Dance", "duration": 23, "is_fixed": False},
            {"task_name": "Reading", "duration": 45, "is_fixed": False},
        ]
        result = generate_schedule(
            540, 900, tasks, ordering_mode=STRICT_INPUT_ORDER
        )
        titles = self._task_titles(result)
        self.assertEqual(titles, ["Study", "Dance", "Reading"])
        self.assertEqual(result["conflicts"], [])
        self.assertEqual(result["ordering_mode"], STRICT_INPUT_ORDER)

    # 2. Intelligent mode can reorder tasks when appropriate
    def test_02_intelligent_mode_reorders_when_appropriate(self):
        # Current time: 15:00 (900). Evening Snacks window: 17:00-19:00 (1020-1140)
        tasks = [
            {"task_name": "Evening Snacks", "duration": 20, "is_fixed": False},
            {"task_name": "Study", "duration": 60, "is_fixed": False},
        ]
        result = generate_schedule(
            900, 1200, tasks, ordering_mode=INTELLIGENT_REORDERING
        )
        titles = self._task_titles(result)
        self.assertEqual(titles, ["Study", "Evening snacks"])
        study_block = next(b for b in result["schedule"] if b["title"] == "Study")
        snacks_block = next(b for b in result["schedule"] if b["title"].lower() == "evening snacks")
        self.assertEqual(study_block["start"], 900)
        self.assertGreaterEqual(snacks_block["start"], 1020)
        self.assertLessEqual(snacks_block["end"], 1140)
        self.assertEqual(result["conflicts"], [])

    # 3. Lookahead cannot bypass input order in strict mode
    def test_03_lookahead_cannot_bypass_input_order_in_strict_mode(self):
        tasks = [
            {"task_name": "Evening Snacks", "duration": 20, "is_fixed": False},
            {"task_name": "Study", "duration": 60, "is_fixed": False},
        ]
        result = generate_schedule(
            900, 1200, tasks, ordering_mode=STRICT_INPUT_ORDER
        )
        titles = self._task_titles(result)
        self.assertEqual(titles, ["Evening snacks", "Study"])
        snacks_block = next(b for b in result["schedule"] if b["title"].lower() == "evening snacks")
        study_block = next(b for b in result["schedule"] if b["title"] == "Study")
        # Must wait until 17:00 (1020) for Evening Snacks, then schedule Study after
        self.assertEqual(snacks_block["start"], 1020)
        self.assertGreaterEqual(study_block["start"], snacks_block["end"])
        self.assertEqual(result["conflicts"], [])

    # 4. Learned preferences cannot silently violate strict input order
    def test_04_learned_preferences_cannot_violate_strict_input_order(self):
        pref = UserPreference(
            user_id=self.user.id,
            preference_type="REPLACE_BREAK_WITH_TASK",
            target_activity="bathing",
            preferred_activity="breakfast",
            relationship="instead_of_break_after",
            rule_description="Prefer Breakfast after bathing"
        )
        self.db.add(pref)
        self.db.commit()

        tasks = [
            {"task_name": "bathing", "duration": 20, "is_fixed": False},
            {"task_name": "study", "duration": 40, "is_fixed": False},
            {"task_name": "breakfast", "duration": 15, "is_fixed": False},
        ]
        result = generate_schedule(
            480, 840, tasks, user_id=self.user.id, db_session=self.db,
            ordering_mode=STRICT_INPUT_ORDER
        )
        titles = [t.lower() for t in self._task_titles(result)]
        self.assertEqual(titles, ["bathing", "study", "breakfast"])

    # 5. Fixed tasks remain at their original times
    def test_05_fixed_tasks_remain_at_original_times_in_both_modes(self):
        tasks = [
            {"task_name": "Study", "duration": 90, "is_fixed": False},
            {"task_name": "Team Sync", "duration": 60, "is_fixed": True, "fixed_start": 600, "fixed_end": 660},
            {"task_name": "Reading", "duration": 30, "is_fixed": False},
        ]
        for mode in (STRICT_INPUT_ORDER, INTELLIGENT_REORDERING):
            result = generate_schedule(540, 900, tasks, ordering_mode=mode)
            sync = next(b for b in result["schedule"] if b["title"] == "Team Sync")
            self.assertEqual(sync["start"], 600)
            self.assertEqual(sync["end"], 660)
            self.assertEqual(sync["category"], "fixed_task")

    # 6. Semantic time windows remain valid
    def test_06_semantic_time_windows_remain_valid(self):
        tasks = [
            {"task_name": "Study", "duration": 120, "is_fixed": False},
            {"task_name": "Breakfast", "duration": 30, "is_fixed": False},
        ]
        # In INTELLIGENT_REORDERING, Breakfast (08:00-10:30) is promoted before 120m Study at 09:00
        result = generate_schedule(540, 900, tasks, ordering_mode=INTELLIGENT_REORDERING)
        breakfast = next(b for b in result["schedule"] if b["title"].lower() == "breakfast")
        self.assertGreaterEqual(breakfast["start"], 480)
        self.assertLessEqual(breakfast["end"], 630)
        self.assertEqual(result["conflicts"], [])

    # 7. Infeasible strict-order schedules return clear conflicts
    def test_07_infeasible_strict_order_returns_clear_conflicts(self):
        # Study 120m (09:00-11:00) followed by Breakfast (08:00-10:30) in STRICT_INPUT_ORDER
        tasks = [
            {"task_name": "Study", "duration": 120, "is_fixed": False},
            {"task_name": "Breakfast", "duration": 30, "is_fixed": False},
        ]
        result = generate_schedule(540, 900, tasks, ordering_mode=STRICT_INPUT_ORDER)
        self.assertTrue(len(result["conflicts"]) >= 1)
        self.assertIn("Breakfast", result["conflicts"][0])
        self.assertIn("strict input order", result["conflicts"][0].lower())
        # Breakfast must NOT be scheduled outside its semantic window
        titles = [t.lower() for t in self._task_titles(result)]
        self.assertNotIn("breakfast", titles)

    # 8. Switching between modes changes scheduling behaviour correctly (API + engine)
    def test_08_switching_modes_via_api_and_default_is_strict(self):
        client = TestClient(app)
        uname = f"api_order_{uuid.uuid4().hex[:8]}"
        res_signup = client.post("/signup", json={
            "username": uname,
            "email": f"{uname}@example.com",
            "password": "password123"
        })
        self.assertEqual(res_signup.status_code, 200)
        res_login = client.post("/login", json={"username": uname, "password": "password123"})
        token = res_login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        payload_tasks = [
            {"task_name": "Evening Snacks", "duration": 20, "is_fixed": False, "input_order": 0},
            {"task_name": "Study", "duration": 60, "is_fixed": False, "input_order": 1},
        ]

        # Default (omitted ordering_mode) must be STRICT_INPUT_ORDER
        res_default = client.post("/schedule", json={
            "day_start": 900,
            "day_end": 1200,
            "tasks": payload_tasks,
            "save_to_history": False
        }, headers=headers)
        self.assertEqual(res_default.status_code, 200)
        data_default = res_default.json()
        self.assertEqual(data_default["ordering_mode"], STRICT_INPUT_ORDER)
        default_titles = [
            b["title"] for b in data_default["schedule"]
            if b["category"] in ("task", "meal", "fixed_task")
        ]
        self.assertEqual(default_titles, ["Evening snacks", "Study"])

        # Switch to INTELLIGENT_REORDERING
        res_intel = client.post("/schedule", json={
            "day_start": 900,
            "day_end": 1200,
            "tasks": payload_tasks,
            "save_to_history": False,
            "ordering_mode": INTELLIGENT_REORDERING
        }, headers=headers)
        self.assertEqual(res_intel.status_code, 200)
        data_intel = res_intel.json()
        self.assertEqual(data_intel["ordering_mode"], INTELLIGENT_REORDERING)
        intel_titles = [
            b["title"] for b in data_intel["schedule"]
            if b["category"] in ("task", "meal", "fixed_task")
        ]
        self.assertEqual(intel_titles, ["Study", "Evening snacks"])

    # 9. Input-order metadata remains intact after reordering
    def test_09_input_order_metadata_intact_after_reordering(self):
        tasks = [
            {"task_name": "Evening Snacks", "duration": 20, "is_fixed": False},
            {"task_name": "Study", "duration": 60, "is_fixed": False},
        ]
        result = generate_schedule(900, 1200, tasks, ordering_mode=INTELLIGENT_REORDERING)
        study_block = next(b for b in result["schedule"] if b["title"] == "Study")
        snacks_block = next(b for b in result["schedule"] if b["title"].lower() == "evening snacks")

        # Study was input index 1, Evening Snacks was input index 0
        self.assertEqual(study_block["input_order"], 1)
        self.assertEqual(snacks_block["input_order"], 0)
        # Even though Study was scheduled earlier
        self.assertLess(study_block["start"], snacks_block["start"])


if __name__ == "__main__":
    unittest.main()
