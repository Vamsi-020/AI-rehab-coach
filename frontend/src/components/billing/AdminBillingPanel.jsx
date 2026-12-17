import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertCircleIcon,
  BarChartIcon,
  CheckCircleIcon,
  CreditCardIcon,
  RefreshIcon,
} from '../common/Icons';
import Button from '../common/Button';
import Card from '../common/Card';
import NavigationTabs from '../common/NavigationTabs';
import ProgressCard from '../progress/ProgressCard';
import {
  downloadInvoicePdf,
  getAdminBillingDashboard,
  getBillingInvoices,
  getBillingPayments,
} from '../../api/client';
import {
  InvoiceDetailModal,
  InvoiceFormModal,
  RecordPaymentModal,
  formatMoney,
  formatPaymentMethodLabel,
  getInvoiceStatusBadge,
} from './BillingModals';

const AdminBillingPanel = ({ patients = [], clinicSettings = null, onToast }) => {
  const [subTab, setSubTab] = useState('invoices'); // 'invoices' | 'directory' | 'payments' | 'revenue'
  const [dashboard, setDashboard] = useState(null);
  const [invoices, setInvoices] = useState([]);
  const [payments, setPayments] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');

  const [invoiceModal, setInvoiceModal] = useState(null); // { mode, invoice }
  const [paymentModalInvoice, setPaymentModalInvoice] = useState(null);
  const [detailInvoice, setDetailInvoice] = useState(null);

  const fetchBillingData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [dashRes, invRes, payRes] = await Promise.all([
        getAdminBillingDashboard(),
        getBillingInvoices({
          search: searchTerm || null,
          statusFilter: statusFilter === 'all' ? null : statusFilter,
          dateFrom: dateFrom || null,
          dateTo: dateTo || null,
        }),
        getBillingPayments().catch(() => ({ payments: [] })),
      ]);
      setDashboard(dashRes);
      setInvoices(invRes?.invoices || []);
      setPayments(payRes?.payments || []);
    } catch (err) {
      setError(err?.message || 'Unable to load clinic billing data.');
    } finally {
      setLoading(false);
    }
  }, [searchTerm, statusFilter, dateFrom, dateTo]);

  useEffect(() => {
    fetchBillingData();
  }, [fetchBillingData]);

  const handleDownloadPdf = async (inv) => {
    try {
      await downloadInvoicePdf(inv.id, inv.invoice_number);
    } catch (err) {
      onToast?.(err?.message || 'Unable to generate PDF invoice.', 'error');
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
      {/* Revenue & Balance KPI Cards */}
      <div className="dashboard-grid">
        <div className="col-3">
          <ProgressCard
            title="Total Revenue Billed"
            value={formatMoney(dashboard?.total_revenue ?? 0)}
            unit="Active Invoices"
            trend={`${dashboard?.total_invoices ?? 0} issued invoices`}
            trendDirection="positive"
            icon={BarChartIcon}
            subtitle="Excludes voided records"
          />
        </div>
        <div className="col-3">
          <ProgressCard
            title="Total Collected"
            value={formatMoney(dashboard?.total_paid ?? 0)}
            unit="Paid"
            trend={`${dashboard?.paid_invoices_count ?? 0} fully paid`}
            trendDirection="positive"
            icon={CheckCircleIcon}
            subtitle="Recorded clinic payments"
          />
        </div>
        <div className="col-3">
          <ProgressCard
            title="Pending Payments"
            value={String(dashboard?.pending_payments_count ?? 0)}
            unit="Open Invoices"
            trend={`${dashboard?.partial_invoices_count ?? 0} partial • ${dashboard?.unpaid_invoices_count ?? 0} unpaid`}
            trendDirection={dashboard?.pending_payments_count > 0 ? 'neutral' : 'positive'}
            icon={CreditCardIcon}
            subtitle={`${dashboard?.overdue_invoices_count ?? 0} overdue`}
          />
        </div>
        <div className="col-3">
          <ProgressCard
            title="Outstanding Balance"
            value={formatMoney(dashboard?.outstanding_balance ?? 0)}
            unit="Due"
            trend="Receivable across active invoices"
            trendDirection={dashboard?.outstanding_balance > 0 ? 'negative' : 'positive'}
            icon={AlertCircleIcon}
            subtitle="Remaining balance to collect"
          />
        </div>
      </div>

      <Card
        title="Clinic Billing & Payment Management"
        subtitle="Issue patient invoices, manage partial or full manual payments, view monthly revenue, and download PDF statements"
        action={
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <Button variant="outline" size="sm" icon={RefreshIcon} onClick={fetchBillingData}>
              Refresh
            </Button>
            <Button
              variant="primary"
              size="sm"
              icon={CreditCardIcon}
              disabled={patients.filter((p) => p.is_active !== false).length === 0}
              onClick={() => setInvoiceModal({ mode: 'create', invoice: null })}
            >
              + Create Invoice
            </Button>
          </div>
        }
      >
        <NavigationTabs
          tabs={[
            { id: 'invoices', label: 'Invoices', count: invoices.length },
            { id: 'directory', label: 'Patient Billing Directory', count: (dashboard?.patient_directory || []).length },
            { id: 'payments', label: 'Payment History', count: payments.length },
            { id: 'revenue', label: 'Monthly Revenue Analytics' },
          ]}
          activeTab={subTab}
          onTabChange={setSubTab}
        />

        {subTab === 'invoices' && (
          <div
            style={{
              display: 'flex',
              gap: 10,
              flexWrap: 'wrap',
              marginBottom: 16,
              paddingBottom: 14,
              borderBottom: '1px solid var(--border-subtle)',
            }}
          >
            <input
              type="text"
              aria-label="Search invoices"
              placeholder="Search invoice #, patient, or service..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="form-input"
              style={{ flex: '1 1 220px', padding: '7px 12px', fontSize: '0.86rem' }}
            />
            <input
              type="date"
              aria-label="Invoice date from"
              value={dateFrom}
              onChange={(e) => setDateFrom(e.target.value)}
              className="form-input"
              style={{ width: 150, padding: '7px 10px', fontSize: '0.86rem' }}
            />
            <input
              type="date"
              aria-label="Invoice date to"
              value={dateTo}
              onChange={(e) => setDateTo(e.target.value)}
              className="form-input"
              style={{ width: 150, padding: '7px 10px', fontSize: '0.86rem' }}
            />
            <select
              aria-label="Filter invoices by status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="form-select"
              style={{ width: 145, padding: '7px 10px', fontSize: '0.86rem' }}
            >
              <option value="all">All Statuses</option>
              <option value="unpaid">Unpaid</option>
              <option value="partial">Partial</option>
              <option value="paid">Paid</option>
              <option value="overdue">Overdue</option>
              <option value="void">Void</option>
            </select>
          </div>
        )}

        {loading ? (
          <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)' }}>
            Loading clinic billing ledger...
          </div>
        ) : error ? (
          <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--danger-text)' }}>
            {error}
          </div>
        ) : (
          <>
            {subTab === 'invoices' && (
              invoices.length === 0 ? (
                <div style={{ padding: '2.5rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                  No invoices found matching the current filters.
                </div>
              ) : (
                <div className="data-table-wrapper">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Invoice #</th>
                        <th>Patient</th>
                        <th>Dates</th>
                        <th>Total</th>
                        <th>Paid / Balance</th>
                        <th>Status</th>
                        <th>Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {invoices.map((inv) => {
                        const canEdit = inv.status === 'unpaid' && Number(inv.amount_paid || 0) === 0;
                        const canPay = inv.status !== 'void' && Number(inv.balance_due || 0) > 0;
                        return (
                          <tr key={inv.id}>
                            <td style={{ fontWeight: 600 }}>
                              <div>{inv.invoice_number}</div>
                              <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                                {inv.description}
                              </div>
                            </td>
                            <td>
                              <div style={{ fontWeight: 600 }}>{inv.patient_name}</div>
                              {inv.patient_email && (
                                <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                                  {inv.patient_email}
                                </div>
                              )}
                            </td>
                            <td style={{ whiteSpace: 'nowrap', fontSize: '0.84rem' }}>
                              <div>Issued: {inv.invoice_date}</div>
                              <div style={{ color: 'var(--text-muted)' }}>Due: {inv.due_date}</div>
                            </td>
                            <td style={{ fontWeight: 600 }}>{formatMoney(inv.total_amount, inv.currency)}</td>
                            <td style={{ fontSize: '0.84rem' }}>
                              <div>Paid: {formatMoney(inv.amount_paid, inv.currency)}</div>
                              <div style={{ fontWeight: 600, color: inv.balance_due > 0 ? 'var(--danger-text)' : 'var(--success-dark)' }}>
                                Due: {formatMoney(inv.balance_due, inv.currency)}
                              </div>
                            </td>
                            <td>{getInvoiceStatusBadge(inv)}</td>
                            <td>
                              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                                {canPay && (
                                  <Button
                                    variant="primary"
                                    size="sm"
                                    onClick={() => setPaymentModalInvoice(inv)}
                                  >
                                    Record Payment
                                  </Button>
                                )}
                                {canEdit && (
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    onClick={() => setInvoiceModal({ mode: 'edit', invoice: inv })}
                                  >
                                    Edit
                                  </Button>
                                )}
                                <Button
                                  variant="outline"
                                  size="sm"
                                  onClick={() => setDetailInvoice(inv)}
                                >
                                  View
                                </Button>
                                <Button
                                  variant="secondary"
                                  size="sm"
                                  onClick={() => handleDownloadPdf(inv)}
                                >
                                  PDF
                                </Button>
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )
            )}

            {subTab === 'directory' && (
              (dashboard?.patient_directory || []).length === 0 ? (
                <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                  No patient billing activity recorded yet.
                </div>
              ) : (
                <div className="data-table-wrapper">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Patient</th>
                        <th>Invoices</th>
                        <th>Total Billed</th>
                        <th>Total Paid</th>
                        <th>Outstanding Balance</th>
                        <th>Open Invoices</th>
                        <th>Last Invoice</th>
                      </tr>
                    </thead>
                    <tbody>
                      {dashboard.patient_directory.map((row) => (
                        <tr key={row.patient_id}>
                          <td>
                            <div style={{ fontWeight: 600 }}>{row.patient_name}</div>
                            {row.patient_email && (
                              <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                                {row.patient_email}
                              </div>
                            )}
                          </td>
                          <td>{row.invoice_count}</td>
                          <td>{formatMoney(row.total_billed)}</td>
                          <td>{formatMoney(row.total_paid)}</td>
                          <td style={{ fontWeight: 600 }}>{formatMoney(row.outstanding_balance)}</td>
                          <td>{row.pending_invoices_count}</td>
                          <td>{row.last_invoice_date || '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )
            )}

            {subTab === 'payments' && (
              payments.length === 0 ? (
                <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                  No payment receipts have been recorded yet.
                </div>
              ) : (
                <div className="data-table-wrapper">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Receipt #</th>
                        <th>Invoice #</th>
                        <th>Patient</th>
                        <th>Method</th>
                        <th>Reference</th>
                        <th>Date</th>
                        <th>Amount</th>
                        <th>Recorded By</th>
                      </tr>
                    </thead>
                    <tbody>
                      {payments.map((p) => (
                        <tr key={p.id}>
                          <td style={{ fontWeight: 600 }}>{p.payment_number}</td>
                          <td>{p.invoice_number}</td>
                          <td>{p.patient_name}</td>
                          <td>{formatPaymentMethodLabel(p.payment_method)}</td>
                          <td>{p.transaction_reference || '—'}</td>
                          <td>{p.payment_date}</td>
                          <td style={{ fontWeight: 600 }}>{formatMoney(p.amount, p.currency)}</td>
                          <td>{p.recorded_by_name}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )
            )}

            {subTab === 'revenue' && (
              (dashboard?.monthly_revenue || []).length === 0 ? (
                <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                  No monthly billing data available yet.
                </div>
              ) : (
                <div className="data-table-wrapper">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Month</th>
                        <th>Invoices Issued</th>
                        <th>Billed Revenue</th>
                        <th>Collected Payments</th>
                      </tr>
                    </thead>
                    <tbody>
                      {dashboard.monthly_revenue.map((m) => (
                        <tr key={m.month}>
                          <td style={{ fontWeight: 600 }}>{m.month}</td>
                          <td>{m.invoice_count}</td>
                          <td>{formatMoney(m.billed_amount)}</td>
                          <td style={{ fontWeight: 600 }}>{formatMoney(m.collected_amount)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )
            )}
          </>
        )}
      </Card>

      {invoiceModal && (
        <InvoiceFormModal
          mode={invoiceModal.mode}
          invoice={invoiceModal.invoice}
          patients={patients}
          clinicSettings={clinicSettings}
          onClose={() => setInvoiceModal(null)}
          onSaved={(saved, mode) => {
            setInvoiceModal(null);
            onToast?.(
              mode === 'create'
                ? `Issued invoice ${saved.invoice_number} for ${saved.patient_name}.`
                : `Updated invoice ${saved.invoice_number}.`
            );
            fetchBillingData();
          }}
        />
      )}

      {paymentModalInvoice && (
        <RecordPaymentModal
          invoice={paymentModalInvoice}
          onClose={() => setPaymentModalInvoice(null)}
          onRecorded={(res) => {
            setPaymentModalInvoice(null);
            onToast?.(
              `Recorded payment ${res.payment.payment_number} (${formatMoney(res.payment.amount, res.payment.currency)}) for ${res.invoice.invoice_number}.`
            );
            fetchBillingData();
          }}
        />
      )}

      {detailInvoice && (
        <InvoiceDetailModal
          invoice={detailInvoice}
          isAdmin
          onClose={() => setDetailInvoice(null)}
          onVoided={(voided) => {
            setDetailInvoice(null);
            onToast?.(`Voided invoice ${voided.invoice_number} without deleting audit history.`);
            fetchBillingData();
          }}
        />
      )}
    </div>
  );
};

export default AdminBillingPanel;
