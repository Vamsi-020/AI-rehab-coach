"""Backend tests for Phase 23 Advanced Reports & Exports (PDF, CSV, XLSX, RBAC)."""

from datetime import datetime
import io
from typing import Any, Dict, List, Optional
from unittest.mock import patch
import zipfile

from bson import ObjectId
from fastapi.testclient import TestClient

from backend.app.core.security import create_access_token
from backend.app.database.collections import Collections
from backend.app.factory import create_application
from backend.app.utils.exporters import sanitize_spreadsheet_cell

app = create_application()
client = TestClient(app)


def _matches_cond(val: Any, cond: Any) -> bool:
    if isinstance(cond, dict):
        for op, exp in cond.items():
            if op == "$in":
                if val not in exp and str(val) not in [str(x) for x in exp]:
                    return False
        return True
    return val == cond or str(val) == str(cond)


def _matches(doc: Dict[str, Any], query: Optional[Dict[str, Any]]) -> bool:
    if not query:
        return True
    for k, v in query.items():
        if k == "$or":
            if not any(_matches(doc, branch) for branch in v):
                return False
        elif not _matches_cond(doc.get(k), v):
            return False
    return True


class _Cursor:
    def __init__(self, docs: List[Dict[str, Any]]):
        self._docs = list(docs)

    def sort(self, field: str, direction: int = 1):
        self._docs.sort(key=lambda d: str(d.get(field) or ""), reverse=(direction < 0))
        return self

    async def to_list(self, length: int = 500) -> List[Dict[str, Any]]:
        return self._docs[:length]


class _Col:
    def __init__(self, docs: Optional[List[Dict[str, Any]]] = None):
        self.docs: List[Dict[str, Any]] = list(docs or [])

    async def find_one(self, query: Dict[str, Any], *args, **kwargs):
        for d in self.docs:
            if _matches(d, query):
                return d
        return None

    def find(self, query: Optional[Dict[str, Any]] = None, *args, **kwargs):
        return _Cursor([d for d in self.docs if _matches(d, query)])

    async def count_documents(self, query: Optional[Dict[str, Any]] = None) -> int:
        return sum(1 for d in self.docs if _matches(d, query))


def _auth_headers(user_doc: Dict[str, Any]) -> Dict[str, str]:
    token = create_access_token(
        subject=str(user_doc["_id"]),
        extra_claims={"role": user_doc["role"]},
    )
    return {"Authorization": f"Bearer {token}"}


def _build_report_store():
    admin_oid = ObjectId()
    pt1_oid = ObjectId()
    pt2_oid = ObjectId()
    pat1_oid = ObjectId()
    pat2_oid = ObjectId()
    prof1_oid = ObjectId()
    prof2_oid = ObjectId()

    users_col = _Col(
        [
            {"_id": admin_oid, "full_name": "Clinic Admin", "email": "admin@clinic.org", "role": "admin", "is_active": True, "status": "active", "created_at": datetime(2026, 11, 1)},
            {"_id": pt1_oid, "full_name": "Dr. Sarah PT", "email": "pt1@clinic.org", "role": "physiotherapist", "is_active": True, "status": "active", "created_at": datetime(2026, 11, 2)},
            {"_id": pt2_oid, "full_name": "Dr. Mike Therapist", "email": "pt2@clinic.org", "role": "therapist", "is_active": True, "status": "active", "created_at": datetime(2026, 11, 3)},
            {"_id": pat1_oid, "full_name": "Alice Patient", "email": "alice@clinic.org", "role": "patient", "is_active": True, "status": "active", "created_at": datetime(2026, 12, 1)},
            {"_id": pat2_oid, "full_name": "=CMD|FormulaInject", "email": "bob@clinic.org", "role": "patient", "is_active": True, "status": "active", "created_at": datetime(2026, 12, 2)},
        ]
    )
    patients_col = _Col(
        [
            {"_id": prof1_oid, "user_id": pat1_oid, "assigned_therapist_id": pt1_oid, "injury_condition": "Rotator Cuff", "protocol_stage": "Phase 2"},
            {"_id": prof2_oid, "user_id": pat2_oid, "assigned_therapist_id": pt2_oid, "injury_condition": "Shoulder Mobility", "protocol_stage": "Phase 1"},
        ]
    )
    therapists_col = _Col(
        [
            {"_id": ObjectId(), "user_id": pt1_oid, "specialty": "Orthopedics"},
            {"_id": ObjectId(), "user_id": pt2_oid, "specialty": "Sports PT"},
        ]
    )
    exercises_col = _Col(
        [
            {"_id": ObjectId(), "slug": "shoulder-abduction-scapular", "name": "Shoulder Abduction (Scapular Plane)", "is_active": True},
        ]
    )
    assignments_col = _Col(
        [
            {"_id": ObjectId(), "patient_id": prof1_oid, "therapist_id": pt1_oid, "exercise_id": "shoulder-abduction-scapular", "exercise_slug": "shoulder-abduction-scapular", "exercise_name": "Shoulder Abduction (Scapular Plane)", "prescribed_reps": 12, "prescribed_sets": 3, "frequency_per_week": 5, "status": "active"},
        ]
    )
    sessions_col = _Col(
        [
            {
                "_id": ObjectId(),
                "patient_id": pat1_oid,
                "exercise_slug": "shoulder-abduction-scapular",
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "reps_completed": 15,
                "sets_completed": 3,
                "average_form_accuracy_pct": 91.5,
                "peak_angle_degrees": 124.0,
                "is_incomplete": False,
                "created_at": datetime(2026, 12, 10, 10, 0),
            },
            {
                "_id": ObjectId(),
                "patient_id": pat2_oid,
                "exercise_slug": "shoulder-abduction-scapular",
                "exercise_name": "Shoulder Abduction (Scapular Plane)",
                "reps_completed": 8,
                "sets_completed": 1,
                "average_form_accuracy_pct": None,
                "peak_angle_degrees": None,
                "is_incomplete": True,
                "created_at": datetime(2026, 12, 12, 11, 0),
            },
        ]
    )
    appointments_col = _Col(
        [
            {
                "_id": ObjectId(),
                "patient_id": pat1_oid,
                "patient_user_id": pat1_oid,
                "patient_name": "Alice Patient",
                "therapist_user_id": pt1_oid,
                "therapist_name": "Dr. Sarah PT",
                "appointment_date": "2026-12-10",
                "start_time": "09:00",
                "end_time": "09:30",
                "duration_minutes": 30,
                "timezone": "UTC",
                "start_at_utc": datetime(2026, 12, 10, 9, 0),
                "end_at_utc": datetime(2026, 12, 10, 9, 30),
                "appointment_type": "rehab_session",
                "reason": "Shoulder review",
                "status": "completed",
            },
            {
                "_id": ObjectId(),
                "patient_id": pat2_oid,
                "patient_user_id": pat2_oid,
                "patient_name": "Bob Patient",
                "therapist_user_id": pt2_oid,
                "therapist_name": "Dr. Mike Therapist",
                "appointment_date": "2026-12-11",
                "start_time": "14:00",
                "end_time": "14:30",
                "duration_minutes": 30,
                "timezone": "UTC",
                "start_at_utc": datetime(2026, 12, 11, 14, 0),
                "end_at_utc": datetime(2026, 12, 11, 14, 30),
                "appointment_type": "follow_up",
                "reason": "Checkup",
                "status": "no_show",
            },
        ]
    )
    invoices_col = _Col(
        [
            {
                "_id": ObjectId(),
                "invoice_number": "INV-202612-AAA111",
                "patient_user_id": pat1_oid,
                "patient_name": "Alice Patient",
                "invoice_date": "2026-12-10",
                "total_cents": 20000,
                "amount_paid_cents": 15000,
                "balance_due_cents": 5000,
                "total_amount": 200.0,
                "amount_paid": 150.0,
                "balance_due": 50.0,
                "status": "partial",
            }
        ]
    )
    payments_col = _Col(
        [
            {
                "_id": ObjectId(),
                "payment_number": "PAY-202612-001",
                "patient_user_id": pat1_oid,
                "payment_date": "2026-12-10",
                "amount_cents": 15000,
                "amount": 150.0,
            }
        ]
    )
    clinic_col = _Col([])

    cols = {
        Collections.USERS: users_col,
        Collections.PATIENTS: patients_col,
        Collections.THERAPISTS: therapists_col,
        Collections.EXERCISES: exercises_col,
        Collections.EXERCISE_ASSIGNMENTS: assignments_col,
        Collections.REHABILITATION_SESSIONS: sessions_col,
        Collections.APPOINTMENTS: appointments_col,
        Collections.INVOICES: invoices_col,
        Collections.PAYMENTS: payments_col,
        Collections.CLINIC_SETTINGS: clinic_col,
    }
    return {
        "cols": cols,
        "admin": users_col.docs[0],
        "pt1": users_col.docs[1],
        "pt2": users_col.docs[2],
        "pat1": users_col.docs[3],
        "pat2": users_col.docs[4],
        "prof1_oid": prof1_oid,
        "prof2_oid": prof2_oid,
    }


def test_admin_comprehensive_reports_date_filters_and_exports():
    """Verify Admin reports compute real MongoDB KPIs and produce valid CSV, XLSX, and PDF exports."""
    store = _build_report_store()
    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda n: store["cols"].get(n)):
        # Invalid date order rejected -> 422
        bad = client.get(
            "/api/v1/reports/admin?date_from=2026-12-20&date_to=2026-12-01",
            headers=_auth_headers(store["admin"]),
        )
        assert bad.status_code == 422

        res = client.get(
            "/api/v1/reports/admin?date_from=2026-12-01&date_to=2026-12-31&granularity=monthly",
            headers=_auth_headers(store["admin"]),
        )
        assert res.status_code == 200
        body = res.json()
        assert body["clinic_overview"]["total_patients"] == 2
        assert body["clinic_overview"]["new_patients_in_period"] == 2
        assert body["clinic_overview"]["total_sessions"] == 2
        assert body["clinic_overview"]["completed_sessions"] == 1
        assert body["appointment_stats"]["completed_count"] == 1
        assert body["appointment_stats"]["no_show_count"] == 1
        assert body["billing_summary"]["total_revenue"] == 200.0
        assert body["billing_summary"]["total_paid"] == 150.0
        assert body["billing_summary"]["outstanding_balance"] == 50.0
        assert body["exercise_usage"][0]["total_sessions"] == 2
        assert body["exercise_usage"][0]["avg_form_accuracy_pct"] == 91.5
        assert body["period_comparisons"][0]["period_label"] == "2026-12"
        assert body["period_comparisons"][0]["billed_revenue"] == 200.0

        # Yearly granularity check
        yr = client.get("/api/v1/reports/admin?granularity=yearly", headers=_auth_headers(store["admin"]))
        assert yr.status_code == 200
        assert yr.json()["period_comparisons"][0]["period_label"] == "2026"

        # CSV export with spreadsheet formula injection sanitization
        assert sanitize_spreadsheet_cell("=CMD|FormulaInject") == "'=CMD|FormulaInject"
        csv_res = client.get(
            "/api/v1/reports/admin/export/csv?section=patients",
            headers=_auth_headers(store["admin"]),
        )
        assert csv_res.status_code == 200
        assert "text/csv" in csv_res.headers["content-type"]
        assert b"'=CMD|FormulaInject" in csv_res.content

        # XLSX export validates cleanly as OOXML workbook ZIP
        xlsx_res = client.get(
            "/api/v1/reports/admin/export/xlsx",
            headers=_auth_headers(store["admin"]),
        )
        assert xlsx_res.status_code == 200
        assert "spreadsheetml.sheet" in xlsx_res.headers["content-type"]
        zf = zipfile.ZipFile(io.BytesIO(xlsx_res.content))
        names = zf.namelist()
        assert "xl/workbook.xml" in names
        assert "xl/worksheets/sheet1.xml" in names
        assert "xl/worksheets/sheet5.xml" in names

        # Admin PDF export
        pdf_res = client.get(
            "/api/v1/reports/admin/export/pdf",
            headers=_auth_headers(store["admin"]),
        )
        assert pdf_res.status_code == 200
        assert pdf_res.headers["content-type"] == "application/pdf"
        assert pdf_res.content.startswith(b"%PDF-1.4")


def test_physiotherapist_and_patient_report_isolation_and_pdfs():
    """Verify Physiotherapist assigned-only scope, Patient personal scope, and cross-role blocks."""
    store = _build_report_store()
    with patch("backend.app.database.connection.db_manager.get_collection", side_effect=lambda n: store["cols"].get(n)):
        # Non-admins blocked from Admin reports & CSV/XLSX/PDF exports -> 403
        assert client.get("/api/v1/reports/admin", headers=_auth_headers(store["pt1"])).status_code == 403
        assert client.get("/api/v1/reports/admin/export/csv", headers=_auth_headers(store["pt1"])).status_code == 403
        assert client.get("/api/v1/reports/admin/export/xlsx", headers=_auth_headers(store["pat1"])).status_code == 403

        # Physiotherapist PT1 gets ONLY assigned patient Alice & own completed appointment
        pt_res = client.get("/api/v1/reports/therapist", headers=_auth_headers(store["pt1"]))
        assert pt_res.status_code == 200
        pt_body = pt_res.json()
        assert pt_body["assigned_patients_count"] == 1
        assert pt_body["patient_reports"][0]["patient_name"] == "Alice Patient"
        assert pt_body["patient_reports"][0]["avg_accuracy_pct"] == 91.5
        assert pt_body["patient_reports"][0]["peak_angle_degrees"] == 124.0
        assert pt_body["appointment_summary"]["completed_count"] == 1
        assert pt_body["appointment_summary"]["no_show_count"] == 0

        # PT1 PDF export allowed for assigned patient, blocked for unassigned Bob -> 403
        ok_pt_pdf = client.get(
            f"/api/v1/reports/therapist/patients/{store['prof1_oid']}/export/pdf?period=weekly",
            headers=_auth_headers(store["pt1"]),
        )
        assert ok_pt_pdf.status_code == 200
        assert ok_pt_pdf.content.startswith(b"%PDF-1.4")

        denied_pt_pdf = client.get(
            f"/api/v1/reports/therapist/patients/{store['prof2_oid']}/export/pdf",
            headers=_auth_headers(store["pt1"]),
        )
        assert denied_pt_pdf.status_code == 403

        # Patient blocked from therapist reports -> 403
        assert client.get("/api/v1/reports/therapist", headers=_auth_headers(store["pat1"])).status_code == 403

        # Patient 1 personal report contains strictly Alice's progress & appointment history + PDF
        pat_res = client.get("/api/v1/reports/patient?period=all", headers=_auth_headers(store["pat1"]))
        assert pat_res.status_code == 200
        pat_body = pat_res.json()
        assert pat_body["patient_name"] == "Alice Patient"
        assert pat_body["progress_summary"]["session_count"] == 1
        assert pat_body["appointment_summary"]["completed_count"] == 1
        assert len(pat_body["appointments"]) == 1

        pat_pdf = client.get(
            "/api/v1/reports/patient/export/pdf?period=weekly",
            headers=_auth_headers(store["pat1"]),
        )
        assert pat_pdf.status_code == 200
        assert pat_pdf.content.startswith(b"%PDF-1.4")
