"""Phase 15 — Stateful End-to-End Cross-Role Integration Tests (In-Memory Store).

Exercises real FastAPI endpoints end-to-end through TestClient without touching
the live MongoDB Atlas cluster:
Admin -> Physiotherapist -> Patient -> Session Integrity -> Cross-Role Analytics Consistency.
"""

from copy import deepcopy
from datetime import datetime
from unittest.mock import patch

from bson import ObjectId
from fastapi.testclient import TestClient

from backend.app.core.security import hash_password
from backend.app.factory import create_application


class _InMemoryCursor:
    def __init__(self, docs):
        self._docs = list(docs)

    def sort(self, field, direction=1):
        reverse = direction == -1
        self._docs.sort(key=lambda d: str(d.get(field) or ""), reverse=reverse)
        return self

    def skip(self, n):
        self._docs = self._docs[n:]
        return self

    def limit(self, n):
        self._docs = self._docs[:n]
        return self

    async def to_list(self, length=1000):
        return [deepcopy(d) for d in self._docs[:length]]


def _matches_query(doc, query):
    if not query:
        return True
    for k, v in query.items():
        if k == "$or":
            if not any(_matches_query(doc, sub) for sub in v):
                return False
            continue
        doc_val = doc.get(k)
        if isinstance(v, dict):
            if "$in" in v:
                if doc_val not in v["$in"] and str(doc_val) not in [str(x) for x in v["$in"]]:
                    return False
            elif "$nin" in v:
                if doc_val in v["$nin"] or str(doc_val) in [str(x) for x in v["$nin"]]:
                    return False
            elif "$gte" in v:
                if doc_val is None or doc_val < v["$gte"]:
                    return False
            elif "$regex" in v:
                import re
                if not re.search(v["$regex"], str(doc_val or ""), re.IGNORECASE if "i" in v.get("$options", "") else 0):
                    return False
            elif "$exists" in v:
                exists = k in doc
                if exists != bool(v["$exists"]):
                    return False
        else:
            if doc_val != v and str(doc_val) != str(v):
                return False
    return True


class _InMemoryCollection:
    def __init__(self, seed_docs=None):
        self.docs = [deepcopy(d) for d in (seed_docs or [])]

    async def find_one(self, query=None, projection=None):
        for d in self.docs:
            if _matches_query(d, query):
                return deepcopy(d)
        return None

    def find(self, query=None, projection=None):
        matched = [d for d in self.docs if _matches_query(d, query)]
        return _InMemoryCursor(matched)

    async def count_documents(self, query=None):
        return sum(1 for d in self.docs if _matches_query(d, query))

    async def insert_one(self, doc):
        copy_doc = deepcopy(doc)
        if "_id" not in copy_doc:
            copy_doc["_id"] = ObjectId()
        self.docs.append(copy_doc)
        return type("InsertResult", (), {"inserted_id": copy_doc["_id"]})()

    async def update_one(self, query, update_doc):
        for idx, d in enumerate(self.docs):
            if _matches_query(d, query):
                if "$set" in update_doc:
                    for k, v in update_doc["$set"].items():
                        d[k] = deepcopy(v)
                self.docs[idx] = d
                return type("UpdateResult", (), {"matched_count": 1, "modified_count": 1})()
        return type("UpdateResult", (), {"matched_count": 0, "modified_count": 0})()


def _build_in_memory_store():
    now = datetime.utcnow()
    admin_id = ObjectId()
    other_physio_id = ObjectId()
    store = {
        "users": _InMemoryCollection(
            [
                {
                    "_id": admin_id,
                    "full_name": "Clinic Admin",
                    "name": "Clinic Admin",
                    "email": "admin-e2e@clinic.org",
                    "hashed_password": hash_password("AdminPass123!"),
                    "role": "admin",
                    "status": "active",
                    "is_active": True,
                    "created_at": now,
                    "updated_at": now,
                },
                {
                    "_id": other_physio_id,
                    "full_name": "Other Physio",
                    "name": "Other Physio",
                    "email": "other-physio@clinic.org",
                    "hashed_password": hash_password("PhysioPass123!"),
                    "role": "physiotherapist",
                    "status": "active",
                    "is_active": True,
                    "created_at": now,
                    "updated_at": now,
                },
            ]
        ),
        "patients": _InMemoryCollection(),
        "therapists": _InMemoryCollection(),
        "exercises": _InMemoryCollection(
            [
                {
                    "_id": ObjectId(),
                    "slug": "shoulder-abduction-scapular",
                    "name": "Shoulder Abduction (Scapular Plane)",
                    "category": "Shoulder Rehabilitation",
                    "category_key": "shoulder",
                    "description": "Raise arm smoothly in scapular plane.",
                    "target_joint": "shoulder",
                    "difficulty": "gentle",
                    "target_angle_min": 75,
                    "target_angle_max": 105,
                    "target_hold_seconds": 2.0,
                    "default_sets": 3,
                    "default_reps": 10,
                    "technique_tips": ["Keep shoulders level."],
                    "is_active": True,
                },
                {
                    "_id": ObjectId(),
                    "slug": "shoulder-external-rotation",
                    "name": "Shoulder External Rotation",
                    "category": "Shoulder Rehabilitation",
                    "category_key": "shoulder",
                    "description": "Rotate forearm outward.",
                    "target_joint": "shoulder",
                    "difficulty": "moderate",
                    "target_angle_min": 115,
                    "target_angle_max": 145,
                    "target_hold_seconds": 2.0,
                    "default_sets": 3,
                    "default_reps": 10,
                    "technique_tips": ["Keep elbow tucked."],
                    "is_active": True,
                },
                {
                    "_id": ObjectId(),
                    "slug": "seated-knee-extension",
                    "name": "Seated Knee Extension",
                    "category": "Knee Rehabilitation",
                    "category_key": "knee",
                    "description": "Temporarily inactive exercise.",
                    "target_joint": "knee",
                    "difficulty": "gentle",
                    "target_angle_min": 150,
                    "target_angle_max": 180,
                    "target_hold_seconds": 2.0,
                    "default_sets": 3,
                    "default_reps": 10,
                    "technique_tips": [],
                    "is_active": False,
                },
            ]
        ),
        "exercise_assignments": _InMemoryCollection(),
        "rehabilitation_sessions": _InMemoryCollection(),
        "progress_records": _InMemoryCollection(),
        "notifications": _InMemoryCollection(),
    }
    return store


def test_complete_cross_role_end_to_end_workflow():
    app = create_application()
    client = TestClient(app, raise_server_exceptions=False)
    store = _build_in_memory_store()

    with patch(
        "backend.app.database.connection.db_manager.get_collection",
        side_effect=lambda name: store.get(name),
    ):
        # 1. Public patient registration & Admin login
        reg_res = client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "E2E Patient",
                "email": "e2e-patient@clinic.org",
                "password": "PatientPass123!",
                "role": "patient",
            },
        )
        assert reg_res.status_code == 201
        patient_uid = reg_res.json()["user"]["id"]

        admin_login = client.post(
            "/api/v1/auth/login",
            json={"email": "admin-e2e@clinic.org", "password": "AdminPass123!"},
        )
        assert admin_login.status_code == 200
        admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}

        # Admin creates physiotherapist account & assigns patient
        prov_res = client.post(
            "/api/v1/auth/admin/users",
            json={
                "full_name": "Dr. E2E Physio",
                "email": "e2e-physio@clinic.org",
                "password": "PhysioPass123!",
                "role": "physiotherapist",
            },
            headers=admin_headers,
        )
        assert prov_res.status_code == 201
        physio_uid = prov_res.json()["user"]["id"]

        assign_res = client.patch(
            f"/api/v1/admin/patients/{patient_uid}/assign",
            json={"therapist_user_id": physio_uid, "injury_condition": "Rotator Cuff Rehab"},
            headers=admin_headers,
        )
        assert assign_res.status_code == 200
        patient_profile_id = assign_res.json()["patient_profile_id"]
        assert assign_res.json()["assigned_therapist_id"] == physio_uid

        # Account deactivation & reactivation check
        deact = client.patch(
            f"/api/v1/admin/users/{physio_uid}",
            json={"is_active": False},
            headers=admin_headers,
        )
        assert deact.status_code == 200 and deact.json()["is_active"] is False
        disabled_login = client.post(
            "/api/v1/auth/login",
            json={"email": "e2e-physio@clinic.org", "password": "PhysioPass123!"},
        )
        assert disabled_login.status_code == 403

        react = client.patch(
            f"/api/v1/admin/users/{physio_uid}",
            json={"is_active": True},
            headers=admin_headers,
        )
        assert react.status_code == 200 and react.json()["is_active"] is True

        # 2. Physiotherapist login, clinical note & prescription lifecycle
        physio_login = client.post(
            "/api/v1/auth/login",
            json={"email": "e2e-physio@clinic.org", "password": "PhysioPass123!"},
        )
        assert physio_login.status_code == 200
        physio_headers = {"Authorization": f"Bearer {physio_login.json()['access_token']}"}

        # Unassigned physiotherapist blocked
        other_login = client.post(
            "/api/v1/auth/login",
            json={"email": "other-physio@clinic.org", "password": "PhysioPass123!"},
        )
        other_headers = {"Authorization": f"Bearer {other_login.json()['access_token']}"}
        assert client.get(f"/api/v1/therapist/patients/{patient_profile_id}/progress", headers=other_headers).status_code == 403

        # Note + Create/Edit/Pause/Resume/Complete prescription
        note_res = client.post(
            f"/api/v1/therapist/patients/{patient_profile_id}/notes",
            json={"note": "Raise slowly to 90 degrees without shrugging.", "send_notification": True},
            headers=physio_headers,
        )
        assert note_res.status_code == 200 and note_res.json()["notification_sent"] is True

        # Reject prescribing inactive knee exercise
        inactive_rx = client.post(
            "/api/v1/assignments",
            json={
                "patient_id": patient_profile_id,
                "exercise_id": "seated-knee-extension",
                "prescribed_sets": 3,
                "prescribed_reps": 10,
                "frequency_per_week": 5,
            },
            headers=physio_headers,
        )
        assert inactive_rx.status_code in (400, 404)

        rx_create = client.post(
            "/api/v1/assignments",
            json={
                "patient_id": patient_profile_id,
                "exercise_id": "shoulder-abduction-scapular",
                "affected_side": "left",
                "prescribed_sets": 3,
                "prescribed_reps": 10,
                "frequency_per_week": 5,
                "target_rom_degrees": 90,
            },
            headers=physio_headers,
        )
        assert rx_create.status_code == 201
        rx_id = rx_create.json()["id"]

        assert client.put(f"/api/v1/assignments/{rx_id}", json={"prescribed_reps": 12}, headers=physio_headers).json()["prescribed_reps"] == 12
        assert client.put(f"/api/v1/assignments/{rx_id}", json={"status": "paused"}, headers=physio_headers).json()["status"] == "paused"
        assert client.put(f"/api/v1/assignments/{rx_id}", json={"status": "active"}, headers=physio_headers).json()["status"] == "active"

        # 3. Patient workflow, active catalog check, session persistence & idempotency
        ex_list = client.get("/api/v1/exercises").json()
        assert ex_list["total"] == 2
        assert {e["slug"] for e in ex_list["exercises"]} == {
            "shoulder-abduction-scapular",
            "shoulder-external-rotation",
        }

        pat_login = client.post(
            "/api/v1/auth/login",
            json={"email": "e2e-patient@clinic.org", "password": "PatientPass123!"},
        )
        assert pat_login.status_code == 200
        pat_headers = {"Authorization": f"Bearer {pat_login.json()['access_token']}"}

        routine = client.get("/api/v1/assignments/my-routine", headers=pat_headers).json()
        assert routine["total"] == 1 and routine["assignments"][0]["exercise_slug"] == "shoulder-abduction-scapular"

        notifs = client.get("/api/v1/notifications", headers=pat_headers).json()
        assert notifs["unread_count"] >= 1
        notif_types = {n["type"] for n in notifs["notifications"]}
        assert "clinical_feedback" in notif_types
        assert "prescription_assigned" in notif_types
        assert client.patch(f"/api/v1/notifications/{notifs['notifications'][0]['id']}/read", headers=pat_headers).status_code == 200

        session_payload = {
            "exercise_id": "shoulder-abduction-scapular",
            "exercise_slug": "shoulder-abduction-scapular",
            "exercise_name": "Shoulder Abduction (Scapular Plane)",
            "assignment_id": rx_id,
            "sets_completed": 3,
            "reps_completed": 36,
            "duration_seconds": 180,
            "average_form_accuracy_pct": 89.5,
            "peak_angle_degrees": 94.0,
            "compensation_flags": [],
            "client_session_id": "e2e-idem-001",
        }
        s1 = client.post("/api/v1/sessions", json=session_payload, headers=pat_headers)
        s2_dup = client.post("/api/v1/sessions", json=session_payload, headers=pat_headers)
        assert s1.status_code == 201 and s2_dup.status_code == 201
        assert s1.json()["id"] == s2_dup.json()["id"]

        # Complete prescription cleanly
        assert client.delete(f"/api/v1/assignments/{rx_id}", headers=physio_headers).json()["status"] == "completed"

        # 4. Cross-role consistency verification
        p_an = client.get("/api/v1/progress/analytics?period=weekly", headers=pat_headers).json()
        ph_rev = client.get(f"/api/v1/therapist/patients/{patient_profile_id}/progress?period=weekly", headers=physio_headers).json()
        adm_an = client.get("/api/v1/admin/analytics?period=weekly", headers=admin_headers).json()

        assert p_an["completed_sessions_count"] == 1
        assert ph_rev["summary"]["completed_sessions_count"] == 1
        assert adm_an["completed_sessions_count"] == 1

        assert p_an["total_reps_completed"] == ph_rev["summary"]["total_reps_completed"] == adm_an["total_reps_completed"] == 36
        assert p_an["measured_form_accuracy_pct"] == ph_rev["summary"]["measured_form_accuracy_pct"] == adm_an["measured_form_accuracy_pct"] == 89.5
        assert p_an["peak_angle_degrees"] == ph_rev["summary"]["peak_angle_degrees"] == adm_an["peak_angle_degrees"] == 94.0
