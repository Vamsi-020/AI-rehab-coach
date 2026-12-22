"""Stage 2 Patient Registration & Approval API, RBAC, Login Gating, and Isolation Tests."""

import uuid

import pytest
from fastapi.testclient import TestClient

from backend.app.factory import create_application
from backend.tests.pg_test_utils import make_auth_headers, use_pg_test_db

app = create_application()
client = TestClient(app, raise_server_exceptions=False)


class TestStage2RegistrationAndLoginGating:
    def test_self_registration_creates_pending_inactive_without_auto_login(self):
        with use_pg_test_db():
            res = client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Pending Patient",
                    "email": "pending.patient@clinic.org",
                    "password": "PatientPass123!",
                    "injury_condition": "ACL Recovery",
                },
            )
            assert res.status_code == 201
            body = res.json()
            assert body["requires_approval"] is True
            assert "access_token" not in body
            assert body["user"]["role"] == "patient"
            assert body["user"]["status"] == "pending"
            assert body["user"]["is_active"] is False

            # Pending patient cannot log in
            login_res = client.post(
                "/api/v1/auth/login",
                json={"email": "pending.patient@clinic.org", "password": "PatientPass123!"},
            )
            assert login_res.status_code == 403
            assert "pending" in login_res.json()["message"].lower()

    def test_referral_code_registration_validation_and_clinician_match(self):
        with use_pg_test_db() as db:
            pt_active = db.seed_user(email="pt.active@clinic.org", full_name="Dr. Referral", role="physiotherapist")
            db.seed_therapist(user_id=pt_active.id, referral_code="PHYSIO-101", clinic_organization="Main Clinic")

            pt_paused = db.seed_user(email="pt.paused@clinic.org", full_name="Dr. Paused", role="physiotherapist")
            db.seed_therapist(user_id=pt_paused.id, referral_code="PAUSED-99", is_accepting_patients=False)

            bad = client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Invalid Code",
                    "email": "badcode@clinic.org",
                    "password": "PatientPass123!",
                    "referral_code": "DOES-NOT-EXIST",
                },
            )
            assert bad.status_code == 400

            paused = client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Paused Clinician Code",
                    "email": "paused@clinic.org",
                    "password": "PatientPass123!",
                    "referral_code": "PAUSED-99",
                },
            )
            assert paused.status_code == 400

            good = client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Referred Patient",
                    "email": "referred@clinic.org",
                    "password": "PatientPass123!",
                    "referral_code": "physio-101",
                },
            )
            assert good.status_code == 201
            reg_uid = good.json()["user"]["id"]

            list_res = client.get("/api/v1/therapist/registrations", headers=make_auth_headers(pt_active))
            assert list_res.status_code == 200
            data = list_res.json()
            assert data["referral_code"] == "PHYSIO-101"
            assert data["total"] == 1
            assert data["registrations"][0]["user_id"] == reg_uid
            assert data["registrations"][0]["requested_therapist_user_id"] == str(pt_active.id)

    @pytest.mark.parametrize(
        "status_val,is_active_val",
        [
            ("pending", False),
            ("rejected", False),
            ("inactive", False),
            ("active", False),
            ("pending", True),
        ],
    )
    def test_only_active_enabled_users_can_login_or_access_protected_apis(self, status_val, is_active_val):
        with use_pg_test_db() as db:
            u = db.seed_user(
                email=f"{status_val}.{is_active_val}@clinic.org",
                password="PatientPass123!",
                status=status_val,
                is_active=is_active_val,
            )
            login_res = client.post(
                "/api/v1/auth/login",
                json={"email": u.email, "password": "PatientPass123!"},
            )
            assert login_res.status_code == 403

            me_res = client.get("/api/v1/auth/me", headers=make_auth_headers(u))
            assert me_res.status_code == 403

    def test_existing_active_patient_access_preserved(self):
        with use_pg_test_db() as db:
            active_pat = db.seed_user(
                email="legacy.active@clinic.org",
                password="PatientPass123!",
                role="patient",
                status="active",
                is_active=True,
            )
            login_res = client.post(
                "/api/v1/auth/login",
                json={"email": "legacy.active@clinic.org", "password": "PatientPass123!"},
            )
            assert login_res.status_code == 200
            headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}
            assert client.get("/api/v1/auth/me", headers=headers).status_code == 200
            assert client.get("/api/v1/assignments/my-routine", headers=make_auth_headers(active_pat)).status_code == 200


class TestStage2AdminAndPhysiotherapistApprovalScoping:
    def test_admin_triage_assign_approve_reject_and_minimal_payload(self):
        with use_pg_test_db() as db:
            admin = db.seed_user(email="admin@clinic.org", full_name="Clinic Admin", role="admin")
            pt1 = db.seed_user(email="pt1@clinic.org", full_name="Dr. One", role="physiotherapist")
            pt2 = db.seed_user(email="pt2@clinic.org", full_name="Dr. Two", role="physiotherapist")
            db.seed_therapist(user_id=pt1.id, referral_code="PT1-CODE", clinic_organization="Clinic A")
            db.seed_therapist(user_id=pt2.id, referral_code="PT2-CODE", clinic_organization="Clinic A")

            # Patient 1 registers without referral; Patient 2 registers with PT1 referral
            p_unassigned = client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "No Referral Patient",
                    "email": "noref@clinic.org",
                    "password": "PatientPass123!",
                    "injury_condition": "Meniscus Tear",
                },
            ).json()["user"]["id"]
            p_ref = client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "With Referral Patient",
                    "email": "withref@clinic.org",
                    "password": "PatientPass123!",
                    "injury_condition": "Rotator Cuff",
                    "referral_code": "PT1-CODE",
                },
            ).json()["user"]["id"]

            adm_headers = make_auth_headers(admin)
            pt1_headers = make_auth_headers(pt1)
            pt2_headers = make_auth_headers(pt2)

            # Admin lists all pending registrations with minimal fields only
            adm_regs = client.get("/api/v1/admin/registrations", headers=adm_headers)
            assert adm_regs.status_code == 200
            reg_data = adm_regs.json()
            assert {r["user_id"] for r in reg_data["registrations"]} == {p_unassigned, p_ref}
            for item in reg_data["registrations"]:
                assert "hashed_password" not in item
                assert "medical_notes" not in item
                assert "surgery_date" not in item
                assert "baseline_rom_degrees" not in item

            # Physiotherapists NEVER see unassigned registrations without referral codes
            assert [r["user_id"] for r in client.get("/api/v1/therapist/registrations", headers=pt1_headers).json()["registrations"]] == [p_ref]
            assert client.get("/api/v1/therapist/registrations", headers=pt2_headers).json()["registrations"] == []
            assert client.post(f"/api/v1/therapist/registrations/{p_unassigned}/approve", headers=pt1_headers).status_code == 403
            assert client.post(f"/api/v1/therapist/registrations/{p_ref}/approve", headers=pt2_headers).status_code == 403

            # Pending assigned patient must not appear in active clinician roster until approved
            assign_res = client.patch(
                f"/api/v1/admin/patients/{p_unassigned}/assign",
                headers=adm_headers,
                json={"therapist_user_id": str(pt2.id)},
            )
            assert assign_res.status_code == 200
            assert client.get("/api/v1/therapist/patients", headers=pt2_headers).json()["total"] == 0

            # Admin assignment unlocks ONLY PT2 to see/review p_unassigned (PT1 stays 403)
            assert [r["user_id"] for r in client.get("/api/v1/therapist/registrations", headers=pt2_headers).json()["registrations"]] == [p_unassigned]
            assert client.post(f"/api/v1/therapist/registrations/{p_unassigned}/approve", headers=pt1_headers).status_code == 403

            # PT2 rejects p_unassigned with audit metadata recorded
            rej_res = client.post(
                f"/api/v1/therapist/registrations/{p_unassigned}/reject",
                headers=pt2_headers,
                json={"reason": "Referred to external orthopedic unit"},
            )
            assert rej_res.status_code == 200
            rej_item = rej_res.json()["registration"]
            assert rej_item["status"] == "rejected"
            assert rej_item["is_active"] is False
            assert rej_item["approval_reviewed_by_user_id"] == str(pt2.id)
            assert rej_item["approval_reviewed_at"] is not None
            assert rej_item["approval_rejection_reason"] == "Referred to external orthopedic unit"

            # Rejected patient cannot be re-reviewed or assigned or logged in
            assert client.post(f"/api/v1/admin/registrations/{p_unassigned}/approve", headers=adm_headers).status_code == 400
            assert client.patch(
                f"/api/v1/admin/patients/{p_unassigned}/assign",
                headers=adm_headers,
                json={"therapist_user_id": str(pt1.id)},
            ).status_code == 400
            assert client.post(
                "/api/v1/auth/login",
                json={"email": "noref@clinic.org", "password": "PatientPass123!"},
            ).status_code == 403

            # PT1 approves referral patient -> becomes active, assigned, login permitted
            app_res = client.post(f"/api/v1/therapist/registrations/{p_ref}/approve", headers=pt1_headers)
            assert app_res.status_code == 200
            app_item = app_res.json()["registration"]
            assert app_item["status"] == "active"
            assert app_item["is_active"] is True
            assert app_item["approval_reviewed_by_user_id"] == str(pt1.id)
            assert app_item["assigned_therapist_user_id"] == str(pt1.id)

            assert client.post(
                "/api/v1/auth/login",
                json={"email": "withref@clinic.org", "password": "PatientPass123!"},
            ).status_code == 200
            assert client.get("/api/v1/therapist/patients", headers=pt1_headers).json()["total"] == 1

    def test_role_boundaries_block_patients_and_protect_admin_clinician_accounts(self):
        with use_pg_test_db() as db:
            admin = db.seed_user(email="admin@clinic.org", role="admin")
            pt = db.seed_user(email="pt@clinic.org", role="physiotherapist")
            pt2 = db.seed_user(email="pt2@clinic.org", role="physiotherapist")
            pat = db.seed_user(email="pat@clinic.org", role="patient")
            db.seed_therapist(user_id=pt.id)
            db.seed_therapist(user_id=pt2.id)

            pat_headers = make_auth_headers(pat)
            pt_headers = make_auth_headers(pt)
            adm_headers = make_auth_headers(admin)

            # Unauthenticated / patient callers rejected
            assert client.get("/api/v1/admin/registrations").status_code == 401
            assert client.get("/api/v1/therapist/registrations").status_code == 401
            assert client.get("/api/v1/admin/registrations", headers=pat_headers).status_code == 403
            assert client.get("/api/v1/therapist/registrations", headers=pat_headers).status_code == 403
            assert client.get("/api/v1/admin/registrations", headers=pt_headers).status_code == 403

            # Neither physiotherapist nor admin can approve/reject admin or clinician accounts
            for target_uid in (admin.id, pt2.id):
                assert client.post(f"/api/v1/therapist/registrations/{target_uid}/approve", headers=pt_headers).status_code == 403
                assert client.post(f"/api/v1/therapist/registrations/{target_uid}/reject", headers=pt_headers).status_code == 403
                assert client.post(f"/api/v1/admin/registrations/{target_uid}/approve", headers=adm_headers).status_code == 403
                assert client.post(f"/api/v1/admin/registrations/{target_uid}/reject", headers=adm_headers).status_code == 403

            # Non-existent ID returns 404
            assert client.post(f"/api/v1/admin/registrations/{uuid.uuid4()}/approve", headers=adm_headers).status_code == 404

    def test_reserved_test_tld_returns_422_while_valid_org_domain_succeeds(self):
        with use_pg_test_db() as db:
            db.seed_user(
                email="s2_admin@clinic.org",
                full_name="Stage2 Admin",
                role="admin",
                password="StrongPass123!",
            )
            bad_login = client.post(
                "/api/v1/auth/login",
                json={"email": "s2_admin@clinic.test", "password": "StrongPass123!"},
            )
            assert bad_login.status_code == 422
            assert bad_login.json()["details"][0]["loc"] == ["body", "email"]

            bad_reg = client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Invalid TLD",
                    "email": "s2_pat@clinic.test",
                    "password": "PatientPass123!",
                },
            )
            assert bad_reg.status_code == 422
            assert bad_reg.json()["details"][0]["loc"] == ["body", "email"]

            ok_login = client.post(
                "/api/v1/auth/login",
                json={"email": "s2_admin@clinic.org", "password": "StrongPass123!"},
            )
            assert ok_login.status_code == 200
