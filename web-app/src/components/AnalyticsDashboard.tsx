import { useEffect, useMemo, useState } from 'react'
import {
  getErrorMessage,
  getSmartAnalytics,
  type ReceiptCategory,
  type SmartAnalytics,
  type SmartAnalyticsPayment,
  type Transaction,
} from '../services/backend'

interface AnalyticsDashboardProps {
  categories: ReceiptCategory[]
  refreshVersion: number
  onAddTransaction: () => void
  onEditTransaction: (transaction: Transaction) => void
  onDeleteTransaction: (transaction: Transaction) => void
}

const formatCurrency = (amount: number) =>
  new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 2,
  }).format(amount)

const dateBoundary = (date: string, endOfDay = false) =>
  date ? `${date}T${endOfDay ? '23:59:59' : '00:00:00'}` : undefined

function toTransaction(payment: SmartAnalyticsPayment): Transaction {
  return {
    id: payment.id,
    receipt_id: payment.receipt_id,
    payer_name: payment.payer_name,
    transaction_id: payment.transaction_id,
    amount: String(payment.amount),
    transaction_date: payment.transaction_date,
    payment_method: payment.payment_method,
    reference_number: payment.reference_number,
    duplicate_status: payment.duplicate_status,
    created_at: payment.created_at,
  }
}

function AnalyticsDashboard({
  categories,
  refreshVersion,
  onAddTransaction,
  onEditTransaction,
  onDeleteTransaction,
}: AnalyticsDashboardProps) {
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [categoryId, setCategoryId] = useState('')
  const [receiptId, setReceiptId] = useState('')
  const [paymentPage, setPaymentPage] = useState(1)
  const [analytics, setAnalytics] = useState<SmartAnalytics | null>(null)
  const [completedRequestKey, setCompletedRequestKey] = useState<string | null>(null)
  const [error, setError] = useState('')
  const requestKey = JSON.stringify([dateFrom, dateTo, categoryId, receiptId, paymentPage, refreshVersion])
  const loading = completedRequestKey !== requestKey

  useEffect(() => {
    let active = true
    getSmartAnalytics({
      date_from: dateBoundary(dateFrom),
      date_to: dateBoundary(dateTo, true),
      category_id: categoryId ? Number(categoryId) : undefined,
      receipt_id: receiptId ? Number(receiptId) : undefined,
      payment_page: paymentPage,
      payment_page_size: 20,
    })
      .then(data => {
        if (active) {
          setAnalytics(data)
          setError('')
        }
      })
      .catch(requestError => {
        if (active) setError(getErrorMessage(requestError, 'Could not load smart analytics.'))
      })
      .finally(() => {
        if (active) setCompletedRequestKey(requestKey)
      })
    return () => {
      active = false
    }
  }, [dateFrom, dateTo, categoryId, receiptId, paymentPage, refreshVersion, requestKey])

  const highestReceipt = useMemo(() => {
    if (!analytics) return null
    return analytics.receipts
      .filter(receipt => receipt.transaction_count > 0)
      .reduce<(typeof analytics.receipts)[number] | null>(
        (highest, receipt) => !highest || Number(receipt.recorded_amount) > Number(highest.recorded_amount)
          ? receipt
          : highest,
        null,
      )
  }, [analytics])
  const lowestReceipt = useMemo(() => {
    if (!analytics) return null
    return analytics.receipts
      .filter(receipt => receipt.transaction_count > 0)
      .reduce<(typeof analytics.receipts)[number] | null>(
        (lowest, receipt) => !lowest || Number(receipt.recorded_amount) < Number(lowest.recorded_amount)
          ? receipt
          : lowest,
        null,
      )
  }, [analytics])
  const maxDailyAmount = Math.max(
    1,
    ...(analytics?.daily_trend.map(day => Number(day.recorded_amount)) ?? []),
  )
  const maxReceiptAmount = Math.max(
    1,
    ...(analytics?.receipts.map(receipt => Number(receipt.recorded_amount)) ?? []),
  )
  const recordedAmount = Number(analytics?.summary.recorded_amount ?? 0)
  const comparisonAmount = analytics?.summary.comparison_period_amount
  let comparisonInsight = 'Select both dates to compare with the previous period.'
  let comparisonLabel = 'Unavailable'
  if (comparisonAmount !== null && comparisonAmount !== undefined) {
    const previousAmount = Number(comparisonAmount)
    if (previousAmount === 0 && recordedAmount > 0) {
      comparisonInsight = 'Recorded activity is new; there was no amount in the previous period.'
      comparisonLabel = 'New activity'
    } else if (previousAmount === 0) {
      comparisonInsight = 'No recorded amount in either period.'
      comparisonLabel = 'No activity'
    } else {
      const change = ((recordedAmount - previousAmount) / previousAmount) * 100
      comparisonLabel = change === 0 ? 'No change' : change > 0 ? 'Growth' : 'Decline'
      comparisonInsight = `${change === 0 ? 'No change' : `${change > 0 ? 'Up' : 'Down'} ${Math.abs(change).toFixed(1)}%`} from ${formatCurrency(previousAmount)} in the previous period.`
    }
  }
  const mostActiveReceipt = analytics?.receipts
    .filter(receipt => receipt.transaction_count > 0)
    .reduce<(typeof analytics.receipts)[number] | null>(
      (mostActive, receipt) => !mostActive || receipt.transaction_count > mostActive.transaction_count
        ? receipt
        : mostActive,
      null,
    ) ?? null

  return (
    <div className="smart-analytics">
      <section className="panel smart-analytics-filters">
        <div className="section-heading">
          <div>
            <h2>Financial filters</h2>
            <p>Every chart, insight, and payment record uses the selected filters.</p>
          </div>
          <button className="primary-button" onClick={onAddTransaction}>＋ Add transaction</button>
        </div>
        <div className="smart-filter-controls">
          <label>
            From
            <input type="date" value={dateFrom} onChange={event => {
              setDateFrom(event.target.value)
              setPaymentPage(1)
            }} />
          </label>
          <label>
            To
            <input type="date" value={dateTo} onChange={event => {
              setDateTo(event.target.value)
              setPaymentPage(1)
            }} />
          </label>
          <label>
            Category
            <select value={categoryId} onChange={event => {
              setCategoryId(event.target.value)
              setReceiptId('')
              setPaymentPage(1)
            }}>
              <option value="">All categories</option>
              {categories.map(category => <option key={category.id} value={category.id}>{category.name}</option>)}
            </select>
          </label>
          <label>
            Receipt
            <select value={receiptId} onChange={event => {
              setReceiptId(event.target.value)
              setPaymentPage(1)
            }}>
              <option value="">All receipts</option>
              {analytics?.receipts.map(receipt => (
                <option key={receipt.receipt_id} value={receipt.receipt_id}>
                  {receipt.receipt_title} (#{receipt.receipt_id})
                </option>
              ))}
            </select>
          </label>
        </div>
        <p className="smart-data-note">
          This receipt ledger stores transaction amounts and duplicate flags, but not payment outcomes or refunds.
          Revenue, success rates, and payment-status filters are therefore unavailable; possible duplicates are
          shown in the table but excluded from financial totals.
        </p>
        {error && <div className="app-alert" role="alert">{error}</div>}
        {loading && <div className="loading-message" role="status">Updating analytics…</div>}
      </section>

      <section className="stats-grid smart-analytics-stats" aria-label="Financial overview">
        <article className="stat-card">
          <div className="stat-top"><span>Total recorded value</span><span className="stat-icon blue">₹</span></div>
          <h2>{analytics ? formatCurrency(recordedAmount) : '—'}</h2>
          <p className="stat-foot">Unique recorded transactions in this period</p>
        </article>
        <article className="stat-card">
          <div className="stat-top"><span>Transactions</span><span className="stat-icon purple">▤</span></div>
          <h2>{analytics ? analytics.summary.transaction_count : '—'}</h2>
          <p className="stat-foot">Possible duplicates excluded</p>
        </article>
        <article className="stat-card">
          <div className="stat-top"><span>Average value</span><span className="stat-icon green">↗</span></div>
          <h2>{analytics?.summary.average_transaction_value == null
            ? '—'
            : formatCurrency(Number(analytics.summary.average_transaction_value))}</h2>
          <p className="stat-foot">Per unique recorded transaction</p>
        </article>
        <article className="stat-card">
          <div className="stat-top"><span>Possible duplicates</span><span className="stat-icon orange">!</span></div>
          <h2>{analytics ? analytics.summary.possible_duplicates_excluded : '—'}</h2>
          <p className="stat-foot">Not included in totals</p>
        </article>
        <article className="stat-card smart-unavailable-card">
          <div className="stat-top"><span>Gross revenue</span><span className="stat-icon blue">₹</span></div>
          <h2>Not available</h2>
          <p className="stat-foot">Receipt transaction amounts do not identify revenue</p>
        </article>
        <article className="stat-card smart-unavailable-card">
          <div className="stat-top"><span>Payments received</span><span className="stat-icon purple">?</span></div>
          <h2>Not tracked</h2>
          <p className="stat-foot">No collection outcome is stored</p>
        </article>
        <article className="stat-card smart-unavailable-card">
          <div className="stat-top"><span>Successful payments</span><span className="stat-icon green">✓</span></div>
          <h2>Not tracked</h2>
          <p className="stat-foot">Payment status is not stored</p>
        </article>
        <article className="stat-card smart-unavailable-card">
          <div className="stat-top"><span>Pending payments</span><span className="stat-icon orange">◷</span></div>
          <h2>Not tracked</h2>
          <p className="stat-foot">Payment status is not stored</p>
        </article>
        <article className="stat-card smart-unavailable-card">
          <div className="stat-top"><span>Failed payments</span><span className="stat-icon orange">!</span></div>
          <h2>Not tracked</h2>
          <p className="stat-foot">Payment status is not stored</p>
        </article>
        <article className="stat-card smart-unavailable-card">
          <div className="stat-top"><span>Refunded amount</span><span className="stat-icon purple">↩</span></div>
          <h2>Not tracked</h2>
          <p className="stat-foot">Refunds are not stored</p>
        </article>
        <article className="stat-card smart-unavailable-card">
          <div className="stat-top"><span>Net revenue</span><span className="stat-icon blue">₹</span></div>
          <h2>Not available</h2>
          <p className="stat-foot">Revenue and refunds cannot be calculated from this ledger</p>
        </article>
        <article className="stat-card smart-unavailable-card">
          <div className="stat-top"><span>Payment success rate</span><span className="stat-icon green">%</span></div>
          <h2>Not tracked</h2>
          <p className="stat-foot">Payment outcome statuses are not stored</p>
        </article>
      </section>

      <section className="smart-insights-grid">
        <article className="panel smart-insight">
          <span className="smart-insight-label">Highest recorded receipt</span>
          {highestReceipt
            ? <><strong>{formatCurrency(Number(highestReceipt.recorded_amount))}</strong><span>{highestReceipt.receipt_title} · #{highestReceipt.receipt_id}</span></>
            : <span>{analytics ? 'No transactions in the selected results.' : 'Analytics unavailable.'}</span>}
        </article>
        <article className="panel smart-insight">
          <span className="smart-insight-label">Lowest recorded receipt</span>
          {lowestReceipt
            ? <><strong>{formatCurrency(Number(lowestReceipt.recorded_amount))}</strong><span>{lowestReceipt.receipt_title} · #{lowestReceipt.receipt_id}</span></>
            : <span>{analytics ? 'No transactions in the selected results.' : 'Analytics unavailable.'}</span>}
        </article>
        <article className="panel smart-insight">
          <span className="smart-insight-label">Period comparison</span>
          <strong>{comparisonAmount == null ? '—' : comparisonLabel}</strong>
          <span>{comparisonInsight}</span>
        </article>
        <article className="panel smart-insight">
          <span className="smart-insight-label">Most active receipt</span>
          {mostActiveReceipt
            ? <><strong>{mostActiveReceipt.transaction_count} transactions</strong><span>{mostActiveReceipt.receipt_title} · #{mostActiveReceipt.receipt_id}</span></>
            : <span>{analytics ? 'No transactions in the selected results.' : 'Analytics unavailable.'}</span>}
        </article>
      </section>

      <section className="smart-charts-grid">
        <article className="panel smart-chart-panel">
          <div className="section-heading">
            <div><h2>Recorded value over time</h2><p>Daily totals, excluding possible duplicates</p></div>
          </div>
          {analytics?.daily_trend.length ? (
            <div className="smart-trend-chart" role="img" aria-label="Daily recorded transaction value chart">
              {analytics.daily_trend.map(day => (
                <div className="smart-trend-column" key={day.date} title={`${day.date}: ${formatCurrency(Number(day.recorded_amount))}`}>
                  <strong>{formatCurrency(Number(day.recorded_amount))}</strong>
                  <span style={{ height: `${Math.max(4, Number(day.recorded_amount) / maxDailyAmount * 120)}px` }} />
                  <small>{day.date.slice(5)}</small>
                </div>
              ))}
            </div>
          ) : <div className="empty-state">{analytics ? 'No transaction data for this period.' : 'Analytics unavailable.'}</div>}
        </article>
        <article className="panel smart-chart-panel">
          <div className="section-heading">
            <div><h2>Receipt comparison</h2><p>Recorded values by receipt</p></div>
          </div>
          {analytics?.receipts.length ? (
            <div className="smart-receipt-chart">
              {analytics.receipts.map(receipt => (
                <div className="smart-receipt-bar" key={receipt.receipt_id}>
                  <span title={`${receipt.receipt_title} (#${receipt.receipt_id})`}>
                    {receipt.receipt_title} · #{receipt.receipt_id}
                  </span>
                  <div><i style={{ width: `${Number(receipt.recorded_amount) / maxReceiptAmount * 100}%` }} /></div>
                  <strong>{formatCurrency(Number(receipt.recorded_amount))}</strong>
                </div>
              ))}
            </div>
          ) : <div className="empty-state">{analytics ? 'No receipts match these filters.' : 'Analytics unavailable.'}</div>}
        </article>
      </section>

      <section className="panel smart-status-panel">
        <div className="section-heading">
          <div><h2>Payment status distribution</h2><p>Payment outcomes cannot be inferred from a recorded receipt transaction.</p></div>
        </div>
        <div className="smart-status-unavailable">
          <span className="smart-status-mark">?</span>
          <p>Not enough data: the database does not store successful, pending, failed, or refunded payment statuses.</p>
        </div>
      </section>

      <section className="panel smart-data-panel">
        <div className="section-heading">
          <div><h2>Receipt-wise financials</h2><p>Each receipt is shown separately; only non-duplicate transaction amounts are included.</p></div>
        </div>
        <div className="table-wrapper">
          <table>
            <thead>
              <tr><th>RECEIPT</th><th>CATEGORY</th><th>RECORDED VALUE</th><th>TRANSACTIONS</th></tr>
            </thead>
            <tbody>
              {analytics?.receipts.map(receipt => (
                <tr key={receipt.receipt_id}>
                  <td>{receipt.receipt_title} · #{receipt.receipt_id}</td>
                  <td>{receipt.category_name || 'Uncategorized'}</td>
                  <td className="amount-cell">{formatCurrency(Number(receipt.recorded_amount))}</td>
                  <td>{receipt.transaction_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!analytics && <div className="empty-state">Analytics unavailable.</div>}
          {analytics?.receipts.length === 0 && <div className="empty-state">No receipts match these filters.</div>}
        </div>
      </section>

      <section className="panel smart-data-panel">
        <div className="section-heading">
          <div><h2>Payment records</h2><p>All matching records are listed; flagged possible duplicates do not count toward financial totals.</p></div>
        </div>
        <div className="table-wrapper">
          <table>
            <thead>
              <tr>
                <th>TRANSACTION ID</th><th>RECEIPT</th><th>DATE</th><th>AMOUNT</th>
                <th>PAYMENT STATUS</th><th>METHOD</th><th>ACTIONS</th>
              </tr>
            </thead>
            <tbody>
              {analytics?.payments.map(payment => {
                const transaction = toTransaction(payment)
                return (
                  <tr key={payment.id}>
                    <td>{payment.transaction_id || `#${payment.id}`}</td>
                    <td>{payment.receipt_title
                      ? `${payment.receipt_title} · #${payment.receipt_id}`
                      : 'No receipt linked'}</td>
                    <td>{new Date(payment.transaction_date).toLocaleDateString('en-IN')}</td>
                    <td className="amount-cell">{formatCurrency(Number(payment.amount))}</td>
                    <td>
                      <span className={`status-badge ${payment.duplicate_status ? 'pending' : 'verified'}`}>
                        <span />{payment.duplicate_status ? 'Possible duplicate · excluded' : 'Outcome not tracked'}
                      </span>
                    </td>
                    <td>{payment.payment_method || '—'}</td>
                    <td className="row-actions">
                      <button className="text-button" onClick={() => onEditTransaction(transaction)}>Edit</button>
                      <button className="text-button danger-text" onClick={() => onDeleteTransaction(transaction)}>Delete</button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          {!analytics && <div className="empty-state">Analytics unavailable.</div>}
          {analytics?.payments.length === 0 && <div className="empty-state">No payment records match these filters.</div>}
        </div>
        <div className="table-footer">
          <div className="pagination">
            <span>
              {analytics?.payment_count
                ? `Showing ${(analytics.payment_page - 1) * analytics.payment_page_size + 1}–${Math.min(analytics.payment_page * analytics.payment_page_size, analytics.payment_count)} of ${analytics.payment_count} records`
                : 'No payment records'}
            </span>
            <div>
              <button
                className="secondary-button"
                disabled={paymentPage <= 1 || loading}
                onClick={() => setPaymentPage(current => current - 1)}
              >
                Previous
              </button>
              <button
                className="secondary-button"
                disabled={!analytics || paymentPage * analytics.payment_page_size >= analytics.payment_count || loading}
                onClick={() => setPaymentPage(current => current + 1)}
              >
                Next
              </button>
            </div>
          </div>
        </div>
      </section>
    </div>
  )
}

export default AnalyticsDashboard
