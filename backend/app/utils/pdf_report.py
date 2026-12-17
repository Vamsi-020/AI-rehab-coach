"""Pure-Python deterministic PDF 1.4 generator for rehabilitation progress reports.

Generates valid binary PDF documents without requiring external native libraries,
including reporting period, patient summary, exercise breakdowns, session history,
unavailable-data notices, and non-clinical performance disclaimers.
"""

from datetime import datetime
from typing import Any, Dict, List


def _pdf_escape(text: Any) -> str:
    """Escape text safely for PDF 1.4 Latin-1 literal strings."""
    raw = str(text if text is not None else "")
    # Replace common Unicode punctuation with clean ASCII equivalents for WinAnsiEncoding
    replacements = {
        "\u2014": "-",
        "\u2013": "-",
        "\u2022": "*",
        "\u00b0": " deg",
        "\u2192": "->",
        "\u00d7": "x",
        "\u2265": ">=",
        "\u2264": "<=",
    }
    for src, dst in replacements.items():
        raw = raw.replace(src, dst)
    ascii_safe = raw.encode("latin-1", errors="replace").decode("latin-1")
    return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _wrap_text(text: str, max_chars: int = 86) -> List[str]:
    """Wrap long text lines so content fits within standard Letter page margins."""
    words = str(text or "").split()
    if not words:
        return [""]
    lines: List[str] = []
    current = words[0]
    for word in words[1:]:
        if len(current) + 1 + len(word) <= max_chars:
            current += " " + word
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _format_duration(seconds: int) -> str:
    total = max(0, int(seconds or 0))
    mins, secs = divmod(total, 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours}h {mins}m {secs}s"
    return f"{mins}m {secs}s"


def _build_pdf_document(
    pages_lines: List[List[Dict[str, Any]]],
    footer_prefix: str = "AI Rehabilitation Coach - Application-defined metrics (not a medical diagnosis)",
) -> bytes:
    """Compile structured styled line descriptors per page into valid PDF 1.4 bytes."""
    objects: List[bytes] = []

    def add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    # 1: Catalog (placeholder updated once Pages ID is known — allocate IDs explicitly)
    # Use fixed object numbering:
    # 1 = Catalog, 2 = Pages, 3 = Font Regular, 4 = Font Bold
    # Each page -> content stream object + page object
    objects.extend([b"", b"", b"", b""])

    font_regular_id = 3
    font_bold_id = 4
    objects[font_regular_id - 1] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    objects[font_bold_id - 1] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>"

    page_ids: List[int] = []
    for page_idx, lines in enumerate(pages_lines):
        stream_cmds = ["BT"]
        y = 752
        for entry in lines:
            text = _pdf_escape(entry.get("text", ""))
            bold = bool(entry.get("bold", False))
            size = int(entry.get("size", 10))
            step = int(entry.get("step", 14))
            font_ref = "/F2" if bold else "/F1"
            stream_cmds.append(f"{font_ref} {size} Tf")
            stream_cmds.append(f"1 0 0 1 48 {y} Tm")
            stream_cmds.append(f"({text}) Tj")
            y -= step
        # Footer page number
        stream_cmds.append("/F1 8 Tf")
        stream_cmds.append("1 0 0 1 48 32 Tm")
        footer = _pdf_escape(
            f"{footer_prefix} | Page {page_idx + 1} of {len(pages_lines)}"
        )
        stream_cmds.append(f"({footer}) Tj")
        stream_cmds.append("ET")

        stream_bytes = "\n".join(stream_cmds).encode("latin-1", errors="replace")
        content_obj = (
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("latin-1")
            + stream_bytes
            + b"\nendstream"
        )
        content_id = add_obj(content_obj)
        page_obj = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_regular_id} 0 R /F2 {font_bold_id} 0 R >> >> "
            f"/Contents {content_id} 0 R >>"
        ).encode("latin-1")
        page_id = add_obj(page_obj)
        page_ids.append(page_id)

    kids_ref = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = f"<< /Type /Pages /Kids [{kids_ref}] /Count {len(page_ids)} >>".encode("latin-1")

    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: List[int] = [0]
    for idx, obj_body in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{idx} 0 obj\n".encode("latin-1"))
        output.extend(obj_body)
        output.extend(b"\nendobj\n")

    xref_start = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    output.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        output.extend(f"{off:010d} 00000 n \n".encode("latin-1"))

    output.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_start}\n%%EOF\n".encode(
            "latin-1"
        )
    )
    return bytes(output)


def build_patient_progress_pdf(report_data: Dict[str, Any]) -> bytes:
    """Build a binary PDF progress report from strictly scoped single-patient data."""
    all_lines: List[Dict[str, Any]] = []

    def add_line(text: str, bold: bool = False, size: int = 10, step: int = 14) -> None:
        all_lines.append({"text": text, "bold": bold, "size": size, "step": step})

    def add_wrapped(text: str, prefix: str = "", bold: bool = False, size: int = 10, max_chars: int = 86) -> None:
        for i, chunk in enumerate(_wrap_text(text, max_chars=max_chars)):
            line_text = f"{prefix}{chunk}" if i == 0 else f"{' ' * len(prefix)}{chunk}"
            add_line(line_text, bold=bold, size=size, step=13)

    generated_at = report_data.get("generated_at") or datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    period_label = str(report_data.get("period", "weekly")).capitalize()
    date_range = report_data.get("date_range_label") or period_label
    patient_name = report_data.get("patient_name") or "Patient"
    condition = report_data.get("condition") or "Not specified"

    add_line("AI REHABILITATION COACH - PATIENT PROGRESS REPORT", bold=True, size=15, step=22)
    add_line(f"Patient: {patient_name} | Focus/Protocol: {condition}", bold=True, size=10, step=15)
    add_line(f"Reporting Period: {period_label} ({date_range})", size=10, step=14)
    add_line(f"Generated: {generated_at}", size=9, step=18)

    # Overview metrics
    add_line("1. PERIOD SUMMARY (MEASURED RECORDS ONLY)", bold=True, size=11, step=16)
    completed_sessions = int(report_data.get("completed_sessions_count", 0) or 0)
    incomplete_sessions = int(report_data.get("incomplete_sessions_count", 0) or 0)
    missed_routines = int(report_data.get("missed_routines_count", 0) or 0)
    completed_reps = int(report_data.get("total_reps_completed", 0) or 0)
    prescribed_reps = report_data.get("prescribed_reps_total")
    consistency_pct = report_data.get("consistency_pct")
    avg_acc = report_data.get("avg_form_accuracy_pct")
    peak_angle = report_data.get("peak_angle_degrees")
    total_duration_sec = int(report_data.get("total_duration_seconds", 0) or 0)

    acc_str = f"{avg_acc:.1f}%" if isinstance(avg_acc, (int, float)) else "Unavailable (no scored movement)"
    angle_str = f"{peak_angle:.1f} deg" if isinstance(peak_angle, (int, float)) else "Unavailable"
    prescribed_str = str(prescribed_reps) if isinstance(prescribed_reps, int) and prescribed_reps > 0 else "No active prescription target"
    consistency_str = f"{consistency_pct:.1f}%" if isinstance(consistency_pct, (int, float)) else "Unavailable"

    add_line(f"- Completed Sessions: {completed_sessions} | Incomplete Sessions: {incomplete_sessions} | Missed Scheduled Days: {missed_routines}", size=10, step=14)
    add_line(f"- Repetitions Completed: {completed_reps} | Prescribed Volume Target: {prescribed_str}", size=10, step=14)
    add_line(f"- Routine Consistency: {consistency_str} | Total Active Duration: {_format_duration(total_duration_sec)}", size=10, step=14)
    add_line(f"- Measured Form Accuracy Mean: {acc_str} | Peak Joint Angle: {angle_str}", size=10, step=18)

    # Exercise breakdown
    add_line("2. EXERCISE PERFORMANCE BREAKDOWN", bold=True, size=11, step=16)
    exercises: List[Dict[str, Any]] = report_data.get("exercise_breakdown") or []
    if not exercises:
        add_line("No exercise sessions recorded in this reporting period.", size=10, step=16)
    else:
        for ex in exercises:
            ex_acc = (
                f"{ex['avg_form_accuracy_pct']:.1f}%"
                if isinstance(ex.get("avg_form_accuracy_pct"), (int, float))
                else "Unavailable"
            )
            ex_angle = (
                f"{ex['peak_angle_degrees']:.1f} deg"
                if isinstance(ex.get("peak_angle_degrees"), (int, float))
                else "Unavailable"
            )
            ex_prescribed = (
                str(ex["prescribed_reps_total"])
                if isinstance(ex.get("prescribed_reps_total"), int) and ex["prescribed_reps_total"] > 0
                else "N/A"
            )
            add_line(f"* {ex.get('exercise_name', 'Exercise')}", bold=True, size=10, step=13)
            add_line(
                f"  Sessions: {ex.get('session_count', 0)} (Incomplete: {ex.get('incomplete_sessions_count', 0)}) | "
                f"Sets: {ex.get('total_sets', 0)} | Reps: {ex.get('total_reps', 0)} / {ex_prescribed}",
                size=9,
                step=13,
            )
            add_line(
                f"  Duration: {_format_duration(ex.get('total_duration_seconds', 0))} | "
                f"Quality Mean: {ex_acc} | Peak Angle: {ex_angle}",
                size=9,
                step=15,
            )

    # Unavailable-data notices
    notices: List[str] = report_data.get("unavailable_notices") or []
    if notices:
        add_line("3. DATA AVAILABILITY NOTICES", bold=True, size=11, step=16)
        for notice in notices:
            add_wrapped(notice, prefix="- ", size=9)
        add_line("", size=9, step=8)

    # Session history
    add_line("4. SESSION HISTORY (UP TO 20 MOST RECENT IN PERIOD)", bold=True, size=11, step=16)
    sessions: List[Dict[str, Any]] = report_data.get("sessions") or []
    if not sessions:
        add_line("No sessions logged in this reporting period.", size=10, step=15)
    else:
        for s in sessions[:20]:
            dt_str = str(s.get("created_at", ""))[:16].replace("T", " ")
            s_acc = (
                f"{s['average_form_accuracy_pct']:.1f}%"
                if isinstance(s.get("average_form_accuracy_pct"), (int, float))
                else "Unavailable"
            )
            s_ang = (
                f"{s['peak_angle_degrees']:.1f} deg"
                if isinstance(s.get("peak_angle_degrees"), (int, float))
                else "Unavailable"
            )
            status_tag = "Incomplete" if s.get("is_incomplete") else "Completed"
            add_line(
                f"- {dt_str} | {s.get('exercise_name', 'Exercise')} [{status_tag}] | "
                f"{s.get('sets_completed', 0)} sets x {s.get('reps_completed', 0)} reps | "
                f"Acc: {s_acc} | Peak: {s_ang}",
                size=9,
                step=13,
            )

    add_line("", size=9, step=8)
    add_wrapped(
        "Notice: Metrics in this report reflect stored session telemetry and prescription schedules only. "
        "Unavailable metrics indicate unrecorded camera quality or joint-angle data and are never estimated. "
        "This report does not constitute a medical diagnosis or clinical recovery assessment.",
        size=8,
    )

    # Paginate cleanly (~48 lines per page)
    pages: List[List[Dict[str, Any]]] = []
    current_page: List[Dict[str, Any]] = []
    y_cursor = 752
    for line in all_lines:
        if y_cursor - line["step"] < 58 and current_page:
            pages.append(current_page)
            current_page = []
            y_cursor = 752
        current_page.append(line)
        y_cursor -= line["step"]
    if current_page or not pages:
        pages.append(current_page)

    return _build_pdf_document(pages)


def build_invoice_pdf(invoice_data: Dict[str, Any]) -> bytes:
    """Build a binary PDF clinic invoice and payment receipt summary (excludes clinical notes)."""
    all_lines: List[Dict[str, Any]] = []

    def add_line(text: str, bold: bool = False, size: int = 10, step: int = 14) -> None:
        all_lines.append({"text": text, "bold": bold, "size": size, "step": step})

    def add_wrapped(text: str, prefix: str = "", bold: bool = False, size: int = 10, max_chars: int = 86) -> None:
        for i, chunk in enumerate(_wrap_text(text, max_chars=max_chars)):
            line_text = f"{prefix}{chunk}" if i == 0 else f"{' ' * len(prefix)}{chunk}"
            add_line(line_text, bold=bold, size=size, step=13)

    clinic = invoice_data.get("clinic_info") or {}
    clinic_name = str(clinic.get("clinic_name") or "AI REHABILITATION COACH CLINIC").upper()

    currency = str(invoice_data.get("currency") or "USD").upper()
    inv_num = invoice_data.get("invoice_number") or invoice_data.get("id") or "INV"
    status_label = str(invoice_data.get("status") or "unpaid").upper()

    add_line(f"{clinic_name} - BILLING INVOICE", bold=True, size=14, step=20)
    contact_parts = [p for p in [clinic.get("address"), clinic.get("phone"), clinic.get("email"), clinic.get("website")] if p]
    if contact_parts:
        add_wrapped(" | ".join(contact_parts), size=8, max_chars=92)
    add_line(f"Invoice Number: {inv_num}   |   Status: {status_label}", bold=True, size=11, step=16)
    add_line(
        f"Invoice Date: {invoice_data.get('invoice_date', '')}   |   Due Date: {invoice_data.get('due_date', '')}",
        size=10,
        step=16,
    )
    add_line("", size=10, step=6)

    add_line("BILLED TO", bold=True, size=11, step=15)
    add_line(f"Patient Name: {invoice_data.get('patient_name', 'Patient')}", size=10, step=14)
    if invoice_data.get("patient_email"):
        add_line(f"Email: {invoice_data['patient_email']}", size=10, step=14)
    add_line(f"Patient Reference ID: {invoice_data.get('patient_id', '')}", size=9, step=16)

    add_line("ITEMIZED SERVICES", bold=True, size=11, step=16)
    add_wrapped(f"Description: {invoice_data.get('description', 'Rehabilitation Service')}", size=10)
    add_line(
        f"Quantity: {invoice_data.get('quantity', 1)}   |   "
        f"Unit Price: {currency} {float(invoice_data.get('unit_price', 0)):.2f}",
        size=10,
        step=16,
    )

    add_line("FINANCIAL SUMMARY", bold=True, size=11, step=16)
    add_line(f"Subtotal:         {currency} {float(invoice_data.get('subtotal', 0)):.2f}", size=10, step=14)
    add_line(f"Discount:        -{currency} {float(invoice_data.get('discount_amount', 0)):.2f}", size=10, step=14)
    add_line(
        f"Tax ({float(invoice_data.get('tax_rate_pct', 0)):.2f}%):       {currency} {float(invoice_data.get('tax_amount', 0)):.2f}",
        size=10,
        step=14,
    )
    add_line(f"Final Total:      {currency} {float(invoice_data.get('total_amount', 0)):.2f}", bold=True, size=11, step=15)
    add_line(f"Amount Paid:      {currency} {float(invoice_data.get('amount_paid', 0)):.2f}", size=10, step=14)
    add_line(f"Remaining Due:    {currency} {float(invoice_data.get('balance_due', 0)):.2f}", bold=True, size=11, step=18)

    if invoice_data.get("notes"):
        add_wrapped(f"Billing Memo: {invoice_data['notes']}", size=9)
        add_line("", size=9, step=6)

    payments = invoice_data.get("payments") or []
    add_line(f"PAYMENT HISTORY ({len(payments)} RECORDED)", bold=True, size=11, step=15)
    if not payments:
        add_line("No payments recorded for this invoice yet.", size=9, step=14)
    else:
        for p in payments:
            ref_txt = f" | Ref: {p['transaction_reference']}" if p.get("transaction_reference") else ""
            method_txt = str(p.get("payment_method", "")).replace("_", " ").upper()
            add_line(
                f"- {p.get('payment_date', '')} | {p.get('payment_number', '')} | "
                f"{currency} {float(p.get('amount', 0)):.2f} via {method_txt}{ref_txt}",
                size=9,
                step=13,
            )

    if invoice_data.get("void_reason"):
        add_line("", size=9, step=6)
        add_wrapped(f"Void Notice: {invoice_data['void_reason']}", bold=True, size=9)

    pages: List[List[Dict[str, Any]]] = []
    current_page: List[Dict[str, Any]] = []
    y_cursor = 752
    for line in all_lines:
        if y_cursor - line["step"] < 58 and current_page:
            pages.append(current_page)
            current_page = []
            y_cursor = 752
        current_page.append(line)
        y_cursor -= line["step"]
    if current_page or not pages:
        pages.append(current_page)

    return _build_pdf_document(
        pages,
        footer_prefix="AI Rehabilitation Coach - Official Clinic Billing Statement",
    )


def build_admin_clinic_report_pdf(report_data: Dict[str, Any]) -> bytes:
    """Build a binary PDF comprehensive Clinic Operations, Appointment, Billing & Rehab Report."""
    all_lines: List[Dict[str, Any]] = []

    def add_line(text: str, bold: bool = False, size: int = 10, step: int = 14) -> None:
        all_lines.append({"text": text, "bold": bold, "size": size, "step": step})

    def add_wrapped(text: str, prefix: str = "", bold: bool = False, size: int = 9, max_chars: int = 86) -> None:
        for i, chunk in enumerate(_wrap_text(text, max_chars=max_chars)):
            line_text = f"{prefix}{chunk}" if i == 0 else f"{' ' * len(prefix)}{chunk}"
            add_line(line_text, bold=bold, size=size, step=13)

    clinic_name = str(report_data.get("clinic_name") or "AI Rehabilitation Coach Clinic").upper()
    date_range = f"{report_data.get('date_from') or 'Beginning'} to {report_data.get('date_to') or 'Today'}"
    generated_at = report_data.get("generated_at") or datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    ov = report_data.get("clinic_overview") or {}
    appts = report_data.get("appointment_stats") or {}
    bill = report_data.get("billing_summary") or {}
    currency = bill.get("currency", "USD")

    add_line(f"{clinic_name} - CLINIC OPERATIONS & ANALYTICS REPORT", bold=True, size=13, step=20)
    add_line(
        f"Range: {date_range}  |  Granularity: {str(report_data.get('granularity', 'monthly')).capitalize()}  |  Generated: {generated_at}",
        size=9,
        step=16,
    )
    add_line("", size=9, step=4)

    add_line("CLINIC OVERVIEW & SESSION KPIs", bold=True, size=11, step=15)
    add_line(
        f"Total Patients: {ov.get('total_patients', 0)} (Active: {ov.get('active_patients', 0)}, New in range: {ov.get('new_patients_in_period', 0)})",
        size=9,
        step=13,
    )
    add_line(
        f"Physiotherapists: {ov.get('total_physiotherapists', 0)} (Active: {ov.get('active_physiotherapists', 0)}) | Active Rx: {ov.get('active_prescriptions', 0)}",
        size=9,
        step=13,
    )
    add_line(
        f"Rehab Sessions: {ov.get('total_sessions', 0)} total | Completed: {ov.get('completed_sessions', 0)}",
        size=9,
        step=16,
    )

    add_line("APPOINTMENT STATISTICS", bold=True, size=11, step=15)
    add_line(
        f"Total: {appts.get('total', 0)} | Scheduled: {appts.get('scheduled_count', 0)} | Confirmed: {appts.get('confirmed_count', 0)} | Rescheduled: {appts.get('rescheduled_count', 0)}",
        size=9,
        step=13,
    )
    add_line(
        f"Completed: {appts.get('completed_count', 0)} | Cancelled: {appts.get('cancelled_count', 0)} | No-show: {appts.get('no_show_count', 0)}",
        size=9,
        step=16,
    )

    add_line("BILLING & REVENUE SUMMARY", bold=True, size=11, step=15)
    add_line(
        f"Total Revenue: {currency} {float(bill.get('total_revenue', 0)):.2f} | Collected: {currency} {float(bill.get('total_paid', 0)):.2f} | Outstanding: {currency} {float(bill.get('outstanding_balance', 0)):.2f}",
        size=9,
        step=13,
    )
    add_line(
        f"Invoices: {bill.get('invoices_count', 0)} (Paid: {bill.get('paid_invoices_count', 0)}, Pending: {bill.get('pending_payments_count', 0)}, Void: {bill.get('void_invoices_count', 0)})",
        size=9,
        step=16,
    )

    comparisons = report_data.get("period_comparisons") or []
    add_line("MONTHLY / YEARLY COMPARISONS", bold=True, size=11, step=15)
    if not comparisons:
        add_line("No activity recorded in the selected range.", size=9, step=14)
    else:
        for cp in comparisons[:12]:
            add_line(
                f"- {cp.get('period_label', '')}: New Patients={cp.get('new_patients', 0)}, Sessions={cp.get('sessions_count', 0)}, "
                f"Appts={cp.get('appointments_count', 0)}, Billed={currency} {float(cp.get('billed_revenue', 0)):.2f}, Paid={currency} {float(cp.get('collected_revenue', 0)):.2f}",
                size=9,
                step=13,
            )

    add_line("", size=9, step=6)
    workload = report_data.get("physio_workload") or []
    add_line("PHYSIOTHERAPIST WORKLOAD & PERFORMANCE", bold=True, size=11, step=15)
    if not workload:
        add_line("No physiotherapists recorded.", size=9, step=14)
    else:
        for pw in workload[:15]:
            acc_txt = (
                f"{pw['avg_patient_accuracy_pct']:.1f}%"
                if isinstance(pw.get("avg_patient_accuracy_pct"), (int, float))
                else "Unavailable"
            )
            add_line(
                f"- {pw.get('therapist_name', 'PT')}: Patients={pw.get('assigned_patients_count', 0)}, Rx={pw.get('active_prescriptions_count', 0)}, "
                f"Appts={pw.get('appointments_count', 0)}, Sessions={pw.get('sessions_supervised', 0)}, Avg Form Acc={acc_txt}",
                size=9,
                step=13,
            )

    add_line("", size=9, step=6)
    add_wrapped(
        "Notice: All values are computed directly from stored MongoDB records without synthetic estimates.",
        size=8,
    )

    pages: List[List[Dict[str, Any]]] = []
    current_page: List[Dict[str, Any]] = []
    y_cursor = 752
    for line in all_lines:
        if y_cursor - line["step"] < 58 and current_page:
            pages.append(current_page)
            current_page = []
            y_cursor = 752
        current_page.append(line)
        y_cursor -= line["step"]
    if current_page or not pages:
        pages.append(current_page)

    return _build_pdf_document(
        pages,
        footer_prefix=f"{report_data.get('clinic_name') or 'AI Rehabilitation Coach'} - Clinic Operations Report",
    )
