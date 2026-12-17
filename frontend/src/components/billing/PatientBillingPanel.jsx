import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertCircleIcon,
  CheckCircleIcon,
  CreditCardIcon,
  RefreshIcon,
} from '../common/Icons';
import Button from '../common/Button';
import Card from '../common/Card';
import ProgressCard from '../progress/ProgressCard';
import { downloadInvoicePdf, getMyBilling } from '../../api/client';
import {
  InvoiceDetailModal,
  formatMoney,
  formatPaymentMethodLabel,
  getInvoiceStatusBadge,
} from './BillingModals';

const PatientBillingPanel = () => {
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [detailInvoice, setDetailInvoice] = useState(null);
  const [downloadingId, setDownloadingId] = useState(null);

  const fetchMyBilling = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await getMyBilling();
      setSummary(res);
    } catch (err) {
      setError(err?.message || 'Unable to load your billing statements.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchMyBilling();
  }, [fetchMyBilling]);

  const handleDownloadPdf = async (inv) => {
    setDownloadingId(inv.id);
    try {
      await downloadInvoicePdf(inv.id, inv.invoice_number);
    } catch (err) {
      setError(err?.message || 'Unable to download PDF invoice.');
    } finally {
      setDownloadingId(null);
    }
  };

  const invoices = summary?.invoices || [];
  const payments = summary?.payments || [];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
      <div className="dashboard-grid">
        <div className="col-3">
          <ProgressCard
            title="Total Billed"
            value={formatMoney(summary?.total_billed ?? 0)}
            unit="Active Invoices"
            trend={`${summary?.invoice_count ?? 0} total invoices`}
            trendDirection="neutral"
            icon={CreditCardIcon}
            subtitle="Read-only billing ledger"
          />
        </div>
        <div className="col-3">
          <ProgressCard
            title="Total Paid"
            value={formatMoney(summary?.total_paid ?? 0)}
            unit="Paid"
            trend={`${payments.length} payment receipts`}
            trendDirection="positive"
            icon={CheckCircleIcon}
            subtitle="Verified payments recorded"
          />
        </div>
        <div className="col-3">
          <ProgressCard
            title="Outstanding Balance"
            value={formatMoney(summary?.outstanding_balance ?? 0)}
            unit="Remaining"
            trend={
              (summary?.outstanding_balance ?? 0) > 0
                ? `${summary?.pending_invoices_count ?? 0} invoice(s) pending`
                : 'No balance remaining'
            }
            trendDirection={(summary?.outstanding_balance ?? 0) > 0 ? 'negative' : 'positive'}
            icon={AlertCircleIcon}
            subtitle="Due across unpaid/partial invoices"
          />
        </div>
        <div className="col-3">
          <ProgressCard
            title="Pending Invoices"
            value={String(summary?.pending_invoices_count ?? 0)}
            unit="Open"
            trend="Managed by clinic administration"
            trendDirection="neutral"
            icon={CreditCardIcon}
            subtitle="Awaiting completion"
          />
        </div>
      </div>

      <Card
        title="My Invoices"
        subtitle="View your clinic invoices, balances, and download official PDF statements (read-only)"
        action={
          <Button variant="outline" size="sm" icon={RefreshIcon} onClick={fetchMyBilling}>
            Refresh
          </Button>
        }
      >
        {loading ? (
          <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)' }}>
            Loading your invoices...
          </div>
        ) : error ? (
          <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--danger-text)' }}>
            {error}
          </div>
        ) : invoices.length === 0 ? (
          <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)' }}>
            You have no clinic invoices on record yet.
          </div>
        ) : (
          <div className="data-table-wrapper">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Invoice #</th>
                  <th>Service &amp; Dates</th>
                  <th>Total</th>
                  <th>Paid</th>
                  <th>Balance Due</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {invoices.map((inv) => (
                  <tr key={inv.id}>
                    <td style={{ fontWeight: 600 }}>{inv.invoice_number}</td>
                    <td>
                      <div style={{ fontWeight: 600 }}>{inv.description}</div>
                      <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                        Issued: {inv.invoice_date} • Due: {inv.due_date}
                      </div>
                    </td>
                    <td>{formatMoney(inv.total_amount, inv.currency)}</td>
                    <td>{formatMoney(inv.amount_paid, inv.currency)}</td>
                    <td style={{ fontWeight: 600 }}>{formatMoney(inv.balance_due, inv.currency)}</td>
                    <td>{getInvoiceStatusBadge(inv)}</td>
                    <td>
                      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => setDetailInvoice(inv)}
                        >
                          Details
                        </Button>
                        <Button
                          variant="primary"
                          size="sm"
                          disabled={downloadingId === inv.id}
                          onClick={() => handleDownloadPdf(inv)}
                        >
                          {downloadingId === inv.id ? 'Generating...' : 'Download PDF'}
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card
        title="My Payment History"
        subtitle="Verified manual payment receipts recorded for your account"
      >
        {payments.length === 0 ? (
          <div style={{ padding: '1.5rem', textAlign: 'center', color: 'var(--text-muted)' }}>
            No payments have been recorded on your account yet.
          </div>
        ) : (
          <div className="data-table-wrapper">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Receipt #</th>
                  <th>Invoice #</th>
                  <th>Date</th>
                  <th>Method</th>
                  <th>Reference</th>
                  <th>Amount</th>
                </tr>
              </thead>
              <tbody>
                {payments.map((p) => (
                  <tr key={p.id}>
                    <td style={{ fontWeight: 600 }}>{p.payment_number}</td>
                    <td>{p.invoice_number}</td>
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
      </Card>

      {detailInvoice && (
        <InvoiceDetailModal
          invoice={detailInvoice}
          isAdmin={false}
          onClose={() => setDetailInvoice(null)}
        />
      )}
    </div>
  );
};

export default PatientBillingPanel;
