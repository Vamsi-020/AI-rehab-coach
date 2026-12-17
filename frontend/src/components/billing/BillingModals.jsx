import React, { useMemo, useState } from 'react';
import { AlertCircleIcon, CloseIcon } from '../common/Icons';
import Button from '../common/Button';
import {
  createBillingInvoice,
  downloadInvoicePdf,
  recordBillingPayment,
  updateBillingInvoice,
  voidBillingInvoice,
} from '../../api/client';

export const PAYMENT_METHOD_OPTIONS = [
  { value: 'cash', label: 'Cash' },
  { value: 'upi', label: 'UPI' },
  { value: 'bank_transfer', label: 'Bank Transfer' },
  { value: 'card', label: 'Card (Receipt / Auth Code)' },
];

export function formatMoney(amount, currency = 'USD') {
  const num = Number(amount || 0);
  const symbol = String(currency || 'USD').toUpperCase() === 'INR' ? '₹' : '$';
  return `${symbol}${num.toFixed(2)}`;
}

export function getInvoiceStatusBadge(invoice) {
  if (!invoice) return null;
  if (invoice.is_overdue && invoice.status !== 'paid' && invoice.status !== 'void') {
    return <span className="badge badge-danger">Overdue</span>;
  }
  switch (String(invoice.status || 'unpaid').toLowerCase()) {
    case 'paid':
      return <span className="badge badge-success">Paid</span>;
    case 'partial':
      return <span className="badge badge-warning">Partial</span>;
    case 'void':
      return <span className="badge badge-neutral">Void</span>;
    default:
      return <span className="badge badge-primary">Unpaid</span>;
  }
}

export function formatPaymentMethodLabel(method) {
  switch (String(method || '').toLowerCase()) {
    case 'cash':
      return 'Cash';
    case 'upi':
      return 'UPI';
    case 'bank_transfer':
      return 'Bank Transfer';
    case 'card':
      return 'Card';
    default:
      return method || 'Other';
  }
}

function ModalShell({ title, subtitle, maxWidth = 600, onClose, children }) {
  return (
    <div
      className="modal-overlay"
      style={{
        position: 'fixed',
        inset: 0,
        backgroundColor: 'var(--bg-overlay)',
        backdropFilter: 'blur(4px)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex: 1000,
        padding: '1rem',
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        style={{
          background: 'var(--bg-card)',
          borderRadius: 'var(--radius-lg)',
          border: '1px solid var(--border-subtle)',
          boxShadow: 'var(--shadow-lg)',
          width: '100%',
          maxWidth,
          maxHeight: '90vh',
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden',
        }}
      >
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '16px 22px',
            borderBottom: '1px solid var(--border-subtle)',
          }}
        >
          <div>
            <h3 style={{ margin: 0, fontSize: '1.08rem', color: 'var(--text-main)' }}>{title}</h3>
            {subtitle && (
              <p style={{ margin: '2px 0 0', fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                {subtitle}
              </p>
            )}
          </div>
          <button
            type="button"
            aria-label="Close modal"
            onClick={onClose}
            style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-muted)' }}
          >
            <CloseIcon size={18} />
          </button>
        </div>
        <div style={{ padding: '18px 22px', overflowY: 'auto' }}>{children}</div>
      </div>
    </div>
  );
}

export const InvoiceFormModal = ({
  mode = 'create', // 'create' | 'edit'
  invoice = null,
  patients = [],
  clinicSettings = null,
  onClose,
  onSaved,
}) => {
  const todayIso = new Date().toISOString().slice(0, 10);
  const defaultDueIso = (() => {
    const dueDays = Number(clinicSettings?.default_payment_due_days ?? 0);
    if (!dueDays) return todayIso;
    const d = new Date();
    d.setDate(d.getDate() + dueDays);
    return d.toISOString().slice(0, 10);
  })();
  const activePatients = useMemo(
    () => patients.filter((p) => p.is_active !== false),
    [patients]
  );

  const getPatientKey = (p) => p.user_id || p.id || p.patient_id || '';

  const [patientId, setPatientId] = useState(
    invoice?.patient_user_id || invoice?.patient_id || (activePatients[0] ? getPatientKey(activePatients[0]) : '')
  );
  const [invoiceDate, setInvoiceDate] = useState(invoice?.invoice_date || todayIso);
  const [dueDate, setDueDate] = useState(invoice?.due_date || defaultDueIso);
  const [description, setDescription] = useState(invoice?.description || '');
  const [quantity, setQuantity] = useState(invoice?.quantity ?? 1);
  const [unitPrice, setUnitPrice] = useState(invoice?.unit_price ?? 75);
  const [discountAmount, setDiscountAmount] = useState(invoice?.discount_amount ?? 0);
  const [taxRatePct, setTaxRatePct] = useState(
    invoice?.tax_rate_pct ?? (clinicSettings?.default_tax_rate_pct ?? 0)
  );
  const [notes, setNotes] = useState(
    invoice?.notes ?? (clinicSettings?.payment_instructions || '')
  );

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);

  const qtyNum = Math.max(1, Number(quantity) || 1);
  const unitNum = Math.max(0, Number(unitPrice) || 0);
  const subtotalEst = Math.round(qtyNum * unitNum * 100) / 100;
  const discNum = Math.max(0, Number(discountAmount) || 0);
  const taxableEst = Math.max(0, subtotalEst - discNum);
  const taxRateNum = Math.max(0, Math.min(100, Number(taxRatePct) || 0));
  const taxEst = Math.round(taxableEst * (taxRateNum / 100) * 100) / 100;
  const totalEst = Math.round((taxableEst + taxEst) * 100) / 100;

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError(null);

    if (mode === 'create' && !patientId) {
      setError('Please select an active patient.');
      return;
    }
    if (description.trim().length < 2) {
      setError('Please enter a service description.');
      return;
    }
    if (dueDate < invoiceDate) {
      setError('Due date cannot be earlier than invoice date.');
      return;
    }
    if (discNum > subtotalEst) {
      setError('Discount amount cannot exceed subtotal.');
      return;
    }

    setSubmitting(true);
    try {
      let res;
      if (mode === 'create') {
        res = await createBillingInvoice({
          patient_id: patientId,
          invoice_date: invoiceDate,
          due_date: dueDate,
          description: description.trim(),
          quantity: qtyNum,
          unit_price: unitNum,
          discount_amount: discNum,
          tax_rate_pct: taxRateNum,
          currency: clinicSettings?.currency || 'USD',
          notes: notes.trim() || null,
        });
      } else if (invoice) {
        res = await updateBillingInvoice(invoice.id, {
          invoice_date: invoiceDate,
          due_date: dueDate,
          description: description.trim(),
          quantity: qtyNum,
          unit_price: unitNum,
          discount_amount: discNum,
          tax_rate_pct: taxRateNum,
          notes: notes.trim() || '',
        });
      }
      onSaved?.(res, mode);
    } catch (err) {
      setError(err?.message || 'Unable to save invoice.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <ModalShell
      title={mode === 'create' ? 'Create Clinic Invoice' : `Edit Invoice ${invoice?.invoice_number || ''}`}
      subtitle="Final invoice amounts, taxes, and balances are computed authoritatively on the backend."
      maxWidth={620}
      onClose={() => !submitting && onClose?.()}
    >
      {error && (
        <div
          role="alert"
          style={{
            display: 'flex',
            gap: 8,
            padding: '10px 14px',
            marginBottom: 14,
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

      <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        {mode === 'create' && (
          <div>
            <label className="form-label" htmlFor="inv-patient-select">
              Patient *
            </label>
            <select
              id="inv-patient-select"
              className="form-select"
              required
              value={patientId}
              onChange={(e) => setPatientId(e.target.value)}
            >
              <option value="">-- Select Patient --</option>
              {activePatients.map((p) => {
                const key = getPatientKey(p);
                return (
                  <option key={key} value={key}>
                    {p.full_name || p.name} ({p.email || 'Patient'})
                  </option>
                );
              })}
            </select>
          </div>
        )}

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))', gap: 12 }}>
          <div>
            <label className="form-label" htmlFor="inv-date-input">
              Invoice Date *
            </label>
            <input
              id="inv-date-input"
              type="date"
              className="form-input"
              required
              value={invoiceDate}
              onChange={(e) => setInvoiceDate(e.target.value)}
            />
          </div>
          <div>
            <label className="form-label" htmlFor="inv-due-input">
              Due Date *
            </label>
            <input
              id="inv-due-input"
              type="date"
              className="form-input"
              required
              value={dueDate}
              onChange={(e) => setDueDate(e.target.value)}
            />
          </div>
        </div>

        <div>
          <label className="form-label" htmlFor="inv-desc-input">
            Description of Services *
          </label>
          <input
            id="inv-desc-input"
            type="text"
            className="form-input"
            required
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="e.g., 4x Guided Shoulder Rehabilitation Sessions"
          />
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))', gap: 12 }}>
          <div>
            <label className="form-label" htmlFor="inv-qty-input">
              Quantity *
            </label>
            <input
              id="inv-qty-input"
              type="number"
              min={1}
              max={500}
              className="form-input"
              value={quantity}
              onChange={(e) => setQuantity(e.target.value)}
            />
          </div>
          <div>
            <label className="form-label" htmlFor="inv-unit-input">
              Unit Price ($) *
            </label>
            <input
              id="inv-unit-input"
              type="number"
              min={0}
              step="0.01"
              className="form-input"
              value={unitPrice}
              onChange={(e) => setUnitPrice(e.target.value)}
            />
          </div>
          <div>
            <label className="form-label" htmlFor="inv-disc-input">
              Discount ($)
            </label>
            <input
              id="inv-disc-input"
              type="number"
              min={0}
              step="0.01"
              className="form-input"
              value={discountAmount}
              onChange={(e) => setDiscountAmount(e.target.value)}
            />
          </div>
          <div>
            <label className="form-label" htmlFor="inv-tax-input">
              Tax (%)
            </label>
            <input
              id="inv-tax-input"
              type="number"
              min={0}
              max={100}
              step="0.1"
              className="form-input"
              value={taxRatePct}
              onChange={(e) => setTaxRatePct(e.target.value)}
            />
          </div>
        </div>

        <div
          style={{
            padding: '12px 14px',
            borderRadius: 'var(--radius-md)',
            background: 'var(--bg-subtle)',
            border: '1px solid var(--border-subtle)',
            display: 'flex',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: 10,
            fontSize: '0.86rem',
          }}
        >
          <span>Subtotal: <strong>{formatMoney(subtotalEst)}</strong></span>
          <span>Discount: <strong>-{formatMoney(discNum)}</strong></span>
          <span>Tax ({taxRateNum}%): <strong>{formatMoney(taxEst)}</strong></span>
          <span>Estimated Total: <strong>{formatMoney(totalEst)}</strong></span>
        </div>

        <div>
          <label className="form-label" htmlFor="inv-notes-input">
            Billing Notes (Non-Clinical)
          </label>
          <textarea
            id="inv-notes-input"
            rows={2}
            className="form-input"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Optional payment instructions or package details (never include private medical notes)..."
          />
        </div>

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
          <Button variant="outline" size="md" onClick={onClose} disabled={submitting}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" size="md" disabled={submitting}>
            {submitting
              ? 'Saving...'
              : mode === 'create'
              ? 'Issue Invoice'
              : 'Save Invoice'}
          </Button>
        </div>
      </form>
    </ModalShell>
  );
};

export const RecordPaymentModal = ({ invoice, onClose, onRecorded }) => {
  const todayIso = new Date().toISOString().slice(0, 10);
  const [amount, setAmount] = useState(invoice ? String(invoice.balance_due) : '');
  const [paymentMethod, setPaymentMethod] = useState('cash');
  const [transactionRef, setTransactionRef] = useState('');
  const [paymentDate, setPaymentDate] = useState(todayIso);
  const [notes, setNotes] = useState('');
  const [idempotencyKey] = useState(
    () => `pay-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
  );

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);

  if (!invoice) return null;

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError(null);
    const numAmt = Number(amount);
    if (!Number.isFinite(numAmt) || numAmt <= 0) {
      setError('Payment amount must be greater than zero.');
      return;
    }
    if (numAmt > Number(invoice.balance_due) + 0.001) {
      setError(`Payment exceeds remaining balance (${formatMoney(invoice.balance_due, invoice.currency)}).`);
      return;
    }

    setSubmitting(true);
    try {
      const res = await recordBillingPayment(invoice.id, {
        amount: numAmt,
        payment_method: paymentMethod,
        transaction_reference: transactionRef.trim() || null,
        idempotency_key: idempotencyKey,
        payment_date: paymentDate,
        notes: notes.trim() || null,
      });
      onRecorded?.(res);
    } catch (err) {
      setError(err?.message || 'Unable to record payment.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <ModalShell
      title={`Record Payment — ${invoice.invoice_number}`}
      subtitle={`Patient: ${invoice.patient_name} • Remaining balance: ${formatMoney(invoice.balance_due, invoice.currency)}`}
      maxWidth={520}
      onClose={() => !submitting && onClose?.()}
    >
      {error && (
        <div
          role="alert"
          style={{
            display: 'flex',
            gap: 8,
            padding: '10px 14px',
            marginBottom: 14,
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

      <div
        style={{
          padding: '10px 12px',
          marginBottom: 14,
          borderRadius: 'var(--radius-md)',
          background: 'var(--bg-subtle)',
          border: '1px solid var(--border-subtle)',
          fontSize: '0.8rem',
          color: 'var(--text-muted)',
        }}
      >
        Manual clinic payment ledger. For Card, UPI, or Bank Transfer, enter only a safe
        authorization/UTR receipt reference — never enter full card numbers, CVVs, or banking passwords.
      </div>

      <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 12 }}>
          <div>
            <label className="form-label" htmlFor="pay-amount-input">
              Payment Amount ({invoice.currency}) *
            </label>
            <input
              id="pay-amount-input"
              type="number"
              step="0.01"
              min="0.01"
              max={invoice.balance_due}
              className="form-input"
              required
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
          </div>
          <div>
            <label className="form-label" htmlFor="pay-method-select">
              Payment Method *
            </label>
            <select
              id="pay-method-select"
              className="form-select"
              value={paymentMethod}
              onChange={(e) => setPaymentMethod(e.target.value)}
            >
              {PAYMENT_METHOD_OPTIONS.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 12 }}>
          <div>
            <label className="form-label" htmlFor="pay-ref-input">
              Transaction / Receipt Reference
            </label>
            <input
              id="pay-ref-input"
              type="text"
              className="form-input"
              value={transactionRef}
              onChange={(e) => setTransactionRef(e.target.value)}
              placeholder="e.g., UTR-998811 or AUTH-4455"
            />
          </div>
          <div>
            <label className="form-label" htmlFor="pay-date-input">
              Payment Date *
            </label>
            <input
              id="pay-date-input"
              type="date"
              className="form-input"
              required
              value={paymentDate}
              onChange={(e) => setPaymentDate(e.target.value)}
            />
          </div>
        </div>

        <div>
          <label className="form-label" htmlFor="pay-notes-input">
            Receipt Notes (Optional)
          </label>
          <input
            id="pay-notes-input"
            type="text"
            className="form-input"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Optional front-desk receipt note"
          />
        </div>

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
          <Button variant="outline" size="md" onClick={onClose} disabled={submitting}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" size="md" disabled={submitting}>
            {submitting ? 'Recording...' : 'Confirm Payment'}
          </Button>
        </div>
      </form>
    </ModalShell>
  );
};

export const InvoiceDetailModal = ({
  invoice,
  isAdmin = false,
  onClose,
  onVoided,
}) => {
  const [downloading, setDownloading] = useState(false);
  const [voiding, setVoiding] = useState(false);
  const [voidReason, setVoidReason] = useState('');
  const [errMsg, setErrMsg] = useState(null);

  if (!invoice) return null;

  const canVoid = isAdmin && invoice.status === 'unpaid' && Number(invoice.amount_paid || 0) === 0;

  const handleDownloadPdf = async () => {
    setDownloading(true);
    setErrMsg(null);
    try {
      await downloadInvoicePdf(invoice.id, invoice.invoice_number);
    } catch (err) {
      setErrMsg(err?.message || 'Unable to download PDF invoice.');
    } finally {
      setDownloading(false);
    }
  };

  const handleVoid = async () => {
    setVoiding(true);
    setErrMsg(null);
    try {
      const updated = await voidBillingInvoice(invoice.id, voidReason || 'Voided by admin');
      onVoided?.(updated);
    } catch (err) {
      setErrMsg(err?.message || 'Unable to void invoice.');
    } finally {
      setVoiding(false);
    }
  };

  return (
    <ModalShell
      title={`Invoice ${invoice.invoice_number}`}
      subtitle={`${invoice.patient_name} • Issued ${invoice.invoice_date} • Due ${invoice.due_date}`}
      maxWidth={640}
      onClose={onClose}
    >
      {errMsg && (
        <div
          role="alert"
          style={{
            padding: '10px 12px',
            marginBottom: 12,
            borderRadius: 'var(--radius-md)',
            background: 'var(--danger-bg)',
            color: 'var(--danger-text)',
            fontSize: '0.84rem',
          }}
        >
          {errMsg}
        </div>
      )}

      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14, flexWrap: 'wrap', gap: 10 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          {getInvoiceStatusBadge(invoice)}
          <span style={{ fontSize: '0.86rem', color: 'var(--text-muted)' }}>
            {invoice.description}
          </span>
        </div>
        <Button variant="primary" size="sm" onClick={handleDownloadPdf} disabled={downloading}>
          {downloading ? 'Generating PDF...' : 'Download PDF Invoice'}
        </Button>
      </div>

      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))',
          gap: 10,
          padding: 12,
          borderRadius: 'var(--radius-md)',
          background: 'var(--bg-subtle)',
          border: '1px solid var(--border-subtle)',
          marginBottom: 16,
          fontSize: '0.84rem',
        }}
      >
        <div>Qty × Unit<br /><strong>{invoice.quantity} × {formatMoney(invoice.unit_price, invoice.currency)}</strong></div>
        <div>Subtotal<br /><strong>{formatMoney(invoice.subtotal, invoice.currency)}</strong></div>
        <div>Discount<br /><strong>-{formatMoney(invoice.discount_amount, invoice.currency)}</strong></div>
        <div>Tax ({invoice.tax_rate_pct}%)<br /><strong>{formatMoney(invoice.tax_amount, invoice.currency)}</strong></div>
        <div>Total<br /><strong>{formatMoney(invoice.total_amount, invoice.currency)}</strong></div>
        <div>Paid<br /><strong>{formatMoney(invoice.amount_paid, invoice.currency)}</strong></div>
        <div>Balance Due<br /><strong>{formatMoney(invoice.balance_due, invoice.currency)}</strong></div>
      </div>

      {invoice.notes && (
        <p style={{ fontSize: '0.84rem', color: 'var(--text-muted)', margin: '0 0 14px' }}>
          <strong>Billing Note:</strong> {invoice.notes}
        </p>
      )}

      <h4 style={{ margin: '0 0 8px', fontSize: '0.94rem', color: 'var(--text-main)' }}>
        Payment History ({(invoice.payments || []).length})
      </h4>
      {!invoice.payments || invoice.payments.length === 0 ? (
        <p style={{ color: 'var(--text-muted)', fontSize: '0.84rem', margin: '0 0 16px' }}>
          No payments recorded against this invoice yet.
        </p>
      ) : (
        <div className="data-table-wrapper" style={{ marginBottom: 16 }}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Receipt</th>
                <th>Date</th>
                <th>Method</th>
                <th>Reference</th>
                <th>Amount</th>
              </tr>
            </thead>
            <tbody>
              {invoice.payments.map((p) => (
                <tr key={p.id}>
                  <td>{p.payment_number}</td>
                  <td>{p.payment_date}</td>
                  <td>{formatPaymentMethodLabel(p.payment_method)}</td>
                  <td>{p.transaction_reference || '—'}</td>
                  <td style={{ fontWeight: 600 }}>{formatMoney(p.amount, p.currency)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {canVoid && (
        <div
          style={{
            padding: 12,
            borderRadius: 'var(--radius-md)',
            border: '1px solid var(--danger-border)',
            background: 'var(--danger-bg)',
            display: 'flex',
            gap: 8,
            alignItems: 'center',
            flexWrap: 'wrap',
          }}
        >
          <input
            type="text"
            className="form-input"
            value={voidReason}
            onChange={(e) => setVoidReason(e.target.value)}
            placeholder="Optional void reason..."
            style={{ flex: '1 1 200px', padding: '6px 10px', fontSize: '0.84rem' }}
          />
          <Button variant="danger" size="sm" onClick={handleVoid} disabled={voiding}>
            {voiding ? 'Voiding...' : 'Void Unpaid Invoice'}
          </Button>
        </div>
      )}
    </ModalShell>
  );
};
