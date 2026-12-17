import React, { useState } from 'react';
import {
  AlertCircleIcon,
  CalendarIcon,
  CheckCircleIcon,
  CreditCardIcon,
  RefreshIcon,
  ShieldCheckIcon,
} from '../common/Icons';
import Button from '../common/Button';
import Card from '../common/Card';
import { updateAdminClinicSettings } from '../../api/client';

const WEEKDAYS = [
  { id: 'monday', label: 'Mon' },
  { id: 'tuesday', label: 'Tue' },
  { id: 'wednesday', label: 'Wed' },
  { id: 'thursday', label: 'Thu' },
  { id: 'friday', label: 'Fri' },
  { id: 'saturday', label: 'Sat' },
  { id: 'sunday', label: 'Sun' },
];

const CURRENCY_OPTIONS = ['USD', 'INR', 'EUR', 'GBP', 'CAD', 'AUD'];

function buildInitialSettings(initial = null) {
  return {
    clinic_name: initial?.clinic_name || 'AI Rehabilitation Coach Clinic',
    logo_url: initial?.logo_url || '',
    address: initial?.address || '',
    phone: initial?.phone || '',
    email: initial?.email || '',
    website: initial?.website || '',
    working_days:
      Array.isArray(initial?.working_days) && initial.working_days.length > 0
        ? initial.working_days
        : ['monday', 'tuesday', 'wednesday', 'thursday', 'friday'],
    opening_time: initial?.opening_time || '09:00',
    closing_time: initial?.closing_time || '18:00',
    timezone: initial?.timezone || 'UTC',
    default_appointment_duration_minutes: initial?.default_appointment_duration_minutes ?? 30,
    appointment_slot_interval_minutes: initial?.appointment_slot_interval_minutes ?? 15,
    booking_buffer_minutes: initial?.booking_buffer_minutes ?? 0,
    allow_weekend_appointments: Boolean(initial?.allow_weekend_appointments),
    invoice_prefix: initial?.invoice_prefix || 'INV',
    currency: initial?.currency || 'USD',
    default_tax_rate_pct: initial?.default_tax_rate_pct ?? 0,
    default_payment_due_days: initial?.default_payment_due_days ?? 14,
    payment_instructions: initial?.payment_instructions || '',
    notify_patient_on_appointment: initial?.notify_patient_on_appointment ?? true,
    notify_therapist_on_appointment: initial?.notify_therapist_on_appointment ?? true,
    notify_patient_on_invoice: initial?.notify_patient_on_invoice ?? true,
    notify_patient_on_payment: initial?.notify_patient_on_payment ?? true,
    notify_patient_on_clinical_note: initial?.notify_patient_on_clinical_note ?? true,
  };
}

const ClinicSettingsPanel = ({ initialSettings = null, onSaved, onReload, onToast }) => {
  const [form, setForm] = useState(() => buildInitialSettings(initialSettings));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  const toggleWorkingDay = (dayId) => {
    setForm((prev) => {
      const current = prev.working_days || [];
      const exists = current.includes(dayId);
      const next = exists ? current.filter((d) => d !== dayId) : [...current, dayId];
      return { ...prev, working_days: next };
    });
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError(null);

    if (form.clinic_name.trim().length < 2) {
      setError('Clinic name must be at least 2 characters.');
      return;
    }
    if (!form.working_days || form.working_days.length === 0) {
      setError('Select at least one working day.');
      return;
    }
    if (form.closing_time <= form.opening_time) {
      setError('Closing time must be strictly after opening time.');
      return;
    }

    setSaving(true);
    try {
      const updated = await updateAdminClinicSettings({
        clinic_name: form.clinic_name.trim(),
        logo_url: form.logo_url.trim() || null,
        address: form.address.trim() || null,
        phone: form.phone.trim() || null,
        email: form.email.trim() || null,
        website: form.website.trim() || null,
        working_days: form.working_days,
        opening_time: form.opening_time,
        closing_time: form.closing_time,
        timezone: form.timezone.trim() || 'UTC',
        default_appointment_duration_minutes: Number(form.default_appointment_duration_minutes) || 30,
        appointment_slot_interval_minutes: Number(form.appointment_slot_interval_minutes) || 15,
        booking_buffer_minutes: Number(form.booking_buffer_minutes) || 0,
        allow_weekend_appointments: Boolean(form.allow_weekend_appointments),
        invoice_prefix: form.invoice_prefix.trim().toUpperCase(),
        currency: form.currency,
        default_tax_rate_pct: Number(form.default_tax_rate_pct) || 0,
        default_payment_due_days: Number(form.default_payment_due_days) || 0,
        payment_instructions: form.payment_instructions.trim() || null,
        notify_patient_on_appointment: Boolean(form.notify_patient_on_appointment),
        notify_therapist_on_appointment: Boolean(form.notify_therapist_on_appointment),
        notify_patient_on_invoice: Boolean(form.notify_patient_on_invoice),
        notify_patient_on_payment: Boolean(form.notify_patient_on_payment),
        notify_patient_on_clinical_note: Boolean(form.notify_patient_on_clinical_note),
      });
      setForm(buildInitialSettings(updated));
      onSaved?.(updated);
      onToast?.('Clinic Profile & Settings saved to MongoDB and applied to future invoices and schedules.');
    } catch (err) {
      setError(err?.message || 'Failed to save clinic settings.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="dashboard-grid">
      <div className="col-8">
        <Card
          title="Clinic Profile & Operational Settings"
          subtitle="Manage clinic identity, hours, scheduling defaults, invoice rules, and notification preferences"
          action={
            onReload && (
              <Button variant="outline" size="sm" icon={RefreshIcon} onClick={onReload}>
                Reset from DB
              </Button>
            )
          }
        >
          {error && (
            <div
              role="alert"
              style={{
                display: 'flex',
                gap: 8,
                padding: '10px 14px',
                marginBottom: 16,
                borderRadius: 'var(--radius-md)',
                background: 'var(--danger-bg)',
                border: '1px solid var(--danger-border)',
                color: 'var(--danger-text)',
                fontSize: '0.86rem',
              }}
            >
              <AlertCircleIcon size={16} />
              <span>{error}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
            {/* Section 1: Identity & Contact */}
            <div>
              <h4 style={{ margin: '0 0 10px', color: 'var(--text-main)' }}>1. Clinic Identity &amp; Contact</h4>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 12 }}>
                <div>
                  <label className="form-label" htmlFor="clinic-name-input">
                    Clinic Name *
                  </label>
                  <input
                    id="clinic-name-input"
                    type="text"
                    className="form-input"
                    required
                    value={form.clinic_name}
                    onChange={(e) => setForm((p) => ({ ...p, clinic_name: e.target.value }))}
                  />
                </div>
                <div>
                  <label className="form-label" htmlFor="clinic-logo-input">
                    Clinic Logo URL (https:// or /assets/...)
                  </label>
                  <input
                    id="clinic-logo-input"
                    type="text"
                    className="form-input"
                    value={form.logo_url}
                    onChange={(e) => setForm((p) => ({ ...p, logo_url: e.target.value }))}
                    placeholder="https://example.org/logo.png"
                  />
                </div>
                <div>
                  <label className="form-label" htmlFor="clinic-phone-input">
                    Phone Number
                  </label>
                  <input
                    id="clinic-phone-input"
                    type="text"
                    className="form-input"
                    value={form.phone}
                    onChange={(e) => setForm((p) => ({ ...p, phone: e.target.value }))}
                    placeholder="+1-555-0100"
                  />
                </div>
                <div>
                  <label className="form-label" htmlFor="clinic-email-input">
                    Contact Email
                  </label>
                  <input
                    id="clinic-email-input"
                    type="email"
                    className="form-input"
                    value={form.email}
                    onChange={(e) => setForm((p) => ({ ...p, email: e.target.value }))}
                    placeholder="contact@clinic.org"
                  />
                </div>
                <div>
                  <label className="form-label" htmlFor="clinic-website-input">
                    Website
                  </label>
                  <input
                    id="clinic-website-input"
                    type="text"
                    className="form-input"
                    value={form.website}
                    onChange={(e) => setForm((p) => ({ ...p, website: e.target.value }))}
                    placeholder="https://clinic.org"
                  />
                </div>
                <div>
                  <label className="form-label" htmlFor="clinic-address-input">
                    Address
                  </label>
                  <input
                    id="clinic-address-input"
                    type="text"
                    className="form-input"
                    value={form.address}
                    onChange={(e) => setForm((p) => ({ ...p, address: e.target.value }))}
                    placeholder="Street, City, Postal Code"
                  />
                </div>
              </div>
            </div>

            {/* Section 2: Working Days & Operating Hours */}
            <div>
              <h4 style={{ margin: '0 0 10px', color: 'var(--text-main)' }}>2. Working Days &amp; Operating Hours</h4>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 12 }}>
                {WEEKDAYS.map((day) => {
                  const selected = form.working_days.includes(day.id);
                  return (
                    <button
                      key={day.id}
                      type="button"
                      onClick={() => toggleWorkingDay(day.id)}
                      className={`appt-view-btn ${selected ? 'active' : ''}`}
                      style={{
                        border: '1px solid var(--border-subtle)',
                        background: selected ? 'var(--primary-50)' : 'var(--bg-subtle)',
                        color: selected ? 'var(--primary-700)' : 'var(--text-muted)',
                      }}
                    >
                      {day.label}
                    </button>
                  );
                })}
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: 12 }}>
                <div>
                  <label className="form-label" htmlFor="clinic-open-input">
                    Opening Hour
                  </label>
                  <input
                    id="clinic-open-input"
                    type="time"
                    className="form-input"
                    value={form.opening_time}
                    onChange={(e) => setForm((p) => ({ ...p, opening_time: e.target.value }))}
                  />
                </div>
                <div>
                  <label className="form-label" htmlFor="clinic-close-input">
                    Closing Hour
                  </label>
                  <input
                    id="clinic-close-input"
                    type="time"
                    className="form-input"
                    value={form.closing_time}
                    onChange={(e) => setForm((p) => ({ ...p, closing_time: e.target.value }))}
                  />
                </div>
                <div>
                  <label className="form-label" htmlFor="clinic-tz-input">
                    Clinic Timezone
                  </label>
                  <input
                    id="clinic-tz-input"
                    type="text"
                    className="form-input"
                    value={form.timezone}
                    onChange={(e) => setForm((p) => ({ ...p, timezone: e.target.value }))}
                    placeholder="UTC or Asia/Kolkata"
                  />
                </div>
              </div>
            </div>

            {/* Section 3: Appointment & Scheduling Defaults */}
            <div>
              <h4 style={{ margin: '0 0 10px', color: 'var(--text-main)' }}>3. Appointment &amp; Scheduling Preferences</h4>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 12 }}>
                <div>
                  <label className="form-label" htmlFor="clinic-dur-input">
                    Default Duration (min)
                  </label>
                  <input
                    id="clinic-dur-input"
                    type="number"
                    min={10}
                    max={240}
                    className="form-input"
                    value={form.default_appointment_duration_minutes}
                    onChange={(e) =>
                      setForm((p) => ({ ...p, default_appointment_duration_minutes: e.target.value }))
                    }
                  />
                </div>
                <div>
                  <label className="form-label" htmlFor="clinic-interval-input">
                    Slot Interval (min)
                  </label>
                  <input
                    id="clinic-interval-input"
                    type="number"
                    min={5}
                    max={120}
                    className="form-input"
                    value={form.appointment_slot_interval_minutes}
                    onChange={(e) =>
                      setForm((p) => ({ ...p, appointment_slot_interval_minutes: e.target.value }))
                    }
                  />
                </div>
                <div>
                  <label className="form-label" htmlFor="clinic-buffer-input">
                    Buffer Between Visits (min)
                  </label>
                  <input
                    id="clinic-buffer-input"
                    type="number"
                    min={0}
                    max={60}
                    className="form-input"
                    value={form.booking_buffer_minutes}
                    onChange={(e) =>
                      setForm((p) => ({ ...p, booking_buffer_minutes: e.target.value }))
                    }
                  />
                </div>
              </div>
              <label style={{ display: 'inline-flex', alignItems: 'center', gap: 8, marginTop: 10, fontSize: '0.88rem' }}>
                <input
                  type="checkbox"
                  checked={Boolean(form.allow_weekend_appointments)}
                  onChange={(e) =>
                    setForm((p) => ({ ...p, allow_weekend_appointments: e.target.checked }))
                  }
                />
                Allow weekend appointment bookings
              </label>
            </div>

            {/* Section 4: Invoice Defaults */}
            <div>
              <h4 style={{ margin: '0 0 10px', color: 'var(--text-main)' }}>4. Invoice &amp; Billing Defaults</h4>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: 12 }}>
                <div>
                  <label className="form-label" htmlFor="clinic-prefix-input">
                    Invoice Prefix
                  </label>
                  <input
                    id="clinic-prefix-input"
                    type="text"
                    className="form-input"
                    value={form.invoice_prefix}
                    onChange={(e) =>
                      setForm((p) => ({ ...p, invoice_prefix: e.target.value.toUpperCase() }))
                    }
                  />
                </div>
                <div>
                  <label className="form-label" htmlFor="clinic-currency-select">
                    Currency
                  </label>
                  <select
                    id="clinic-currency-select"
                    className="form-select"
                    value={form.currency}
                    onChange={(e) => setForm((p) => ({ ...p, currency: e.target.value }))}
                  >
                    {CURRENCY_OPTIONS.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="form-label" htmlFor="clinic-tax-input">
                    Default Tax (%)
                  </label>
                  <input
                    id="clinic-tax-input"
                    type="number"
                    step="0.1"
                    min={0}
                    max={100}
                    className="form-input"
                    value={form.default_tax_rate_pct}
                    onChange={(e) =>
                      setForm((p) => ({ ...p, default_tax_rate_pct: e.target.value }))
                    }
                  />
                </div>
                <div>
                  <label className="form-label" htmlFor="clinic-due-input">
                    Payment Due Window (Days)
                  </label>
                  <input
                    id="clinic-due-input"
                    type="number"
                    min={0}
                    max={180}
                    className="form-input"
                    value={form.default_payment_due_days}
                    onChange={(e) =>
                      setForm((p) => ({ ...p, default_payment_due_days: e.target.value }))
                    }
                  />
                </div>
              </div>
              <div style={{ marginTop: 10 }}>
                <label className="form-label" htmlFor="clinic-pay-notes">
                  Default Invoice Payment Instructions
                </label>
                <textarea
                  id="clinic-pay-notes"
                  rows={2}
                  className="form-input"
                  value={form.payment_instructions}
                  onChange={(e) =>
                    setForm((p) => ({ ...p, payment_instructions: e.target.value }))
                  }
                  placeholder="e.g., Pay at front desk via Cash/UPI/Card or bank transfer within 14 days."
                />
              </div>
            </div>

            {/* Section 5: Notification Preferences */}
            <div>
              <h4 style={{ margin: '0 0 10px', color: 'var(--text-main)' }}>5. Notification Preferences</h4>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 10, fontSize: '0.88rem' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <input
                    type="checkbox"
                    checked={Boolean(form.notify_patient_on_appointment)}
                    onChange={(e) =>
                      setForm((p) => ({ ...p, notify_patient_on_appointment: e.target.checked }))
                    }
                  />
                  Notify patient on appointment changes
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <input
                    type="checkbox"
                    checked={Boolean(form.notify_therapist_on_appointment)}
                    onChange={(e) =>
                      setForm((p) => ({ ...p, notify_therapist_on_appointment: e.target.checked }))
                    }
                  />
                  Notify physiotherapist on admin bookings
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <input
                    type="checkbox"
                    checked={Boolean(form.notify_patient_on_invoice)}
                    onChange={(e) =>
                      setForm((p) => ({ ...p, notify_patient_on_invoice: e.target.checked }))
                    }
                  />
                  Notify patient when invoice is issued
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <input
                    type="checkbox"
                    checked={Boolean(form.notify_patient_on_payment)}
                    onChange={(e) =>
                      setForm((p) => ({ ...p, notify_patient_on_payment: e.target.checked }))
                    }
                  />
                  Notify patient when payment is recorded
                </label>
              </div>
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', paddingTop: 4 }}>
              <Button type="submit" variant="primary" size="md" icon={CheckCircleIcon} disabled={saving}>
                {saving ? 'Saving Settings...' : 'Save Clinic Settings'}
              </Button>
            </div>
          </form>
        </Card>
      </div>

      {/* Live Clinic Profile Preview Card */}
      <div className="col-4">
        <Card
          title="Clinic Profile Preview"
          subtitle="Live branding, schedule, and invoice header preview"
          badge={<ShieldCheckIcon size={16} />}
        >
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
              {form.logo_url ? (
                <img
                  src={form.logo_url}
                  alt={form.clinic_name || 'Clinic logo'}
                  style={{ width: 52, height: 52, objectFit: 'cover', borderRadius: 10, border: '1px solid var(--border-subtle)' }}
                />
              ) : (
                <div
                  style={{
                    width: 52,
                    height: 52,
                    borderRadius: 10,
                    background: 'var(--primary-50)',
                    color: 'var(--primary-700)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    fontWeight: 700,
                    fontSize: '1.1rem',
                  }}
                >
                  {(form.clinic_name || 'AC').slice(0, 2).toUpperCase()}
                </div>
              )}
              <div>
                <div style={{ fontWeight: 700, fontSize: '1.05rem', color: 'var(--text-main)' }}>
                  {form.clinic_name || 'AI Rehabilitation Coach Clinic'}
                </div>
                <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                  {form.timezone || 'UTC'}
                </div>
              </div>
            </div>

            <div style={{ fontSize: '0.84rem', color: 'var(--text-body)', lineHeight: 1.55 }}>
              {form.address && <div><strong>Address:</strong> {form.address}</div>}
              {form.phone && <div><strong>Phone:</strong> {form.phone}</div>}
              {form.email && <div><strong>Email:</strong> {form.email}</div>}
              {form.website && <div><strong>Website:</strong> {form.website}</div>}
              {!form.address && !form.phone && !form.email && !form.website && (
                <div style={{ color: 'var(--text-muted)' }}>Add address, phone, email, or website to display on invoices and patient views.</div>
              )}
            </div>

            <div
              style={{
                padding: 12,
                borderRadius: 'var(--radius-md)',
                background: 'var(--bg-subtle)',
                border: '1px solid var(--border-subtle)',
                fontSize: '0.82rem',
                display: 'flex',
                flexDirection: 'column',
                gap: 6,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 600 }}>
                <CalendarIcon size={14} />
                <span>Operating Hours Preview</span>
              </div>
              <div>
                Days: {form.working_days.map((d) => d.slice(0, 3).toUpperCase()).join(', ') || 'None'}
              </div>
              <div>
                Hours: {form.opening_time} – {form.closing_time} ({form.default_appointment_duration_minutes}m default slot)
              </div>
            </div>

            <div
              style={{
                padding: 12,
                borderRadius: 'var(--radius-md)',
                background: 'var(--primary-50)',
                border: '1px solid var(--primary-200)',
                fontSize: '0.82rem',
                display: 'flex',
                flexDirection: 'column',
                gap: 6,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 600 }}>
                <CreditCardIcon size={14} />
                <span>Invoice Template Preview</span>
              </div>
              <div>Next Prefix Format: <code>{form.invoice_prefix || 'INV'}-20261217-XXXXXX</code></div>
              <div>Currency: <strong>{form.currency}</strong> • Default Tax: <strong>{form.default_tax_rate_pct}%</strong></div>
              <div>Due Term: {form.default_payment_due_days} days from issue</div>
              {form.payment_instructions && (
                <div style={{ color: 'var(--text-muted)' }}>{form.payment_instructions}</div>
              )}
            </div>
          </div>
        </Card>
      </div>
    </div>
  );
};

export default ClinicSettingsPanel;
