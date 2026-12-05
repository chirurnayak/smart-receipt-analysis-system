import { useEffect, useMemo, useState } from 'react'
import { Activity, Layers, ShieldAlert, TrendingUp, Users } from 'lucide-react'
import {
  CategoryDistributionChart,
  MonthlyExpenseChart,
  OcrStatisticsPanel,
  PaymentTrendsChart,
} from './AnalyticsCharts'
import {
  listReceiptBatches,
  type Receipt,
  type ReceiptBatchSummary,
  type ReceiptCategory,
  type ReceiptFilterSummary,
  type Transaction,
} from '../services/backend'

const formatCurrency = (amount: number) =>
  new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 2,
  }).format(amount)

interface AnalyticsViewProps {
  receipts: Receipt[]
  categories: ReceiptCategory[]
  transactions: Transaction[]
  receiptSummary: ReceiptFilterSummary | null
  onOpenReceiptReview: (receiptId: number) => void
}

function AnalyticsView({
  receipts,
  categories,
  transactions,
  receiptSummary,
  onOpenReceiptReview,
}: AnalyticsViewProps) {
  const [selectedCategoryFilter, setSelectedCategoryFilter] = useState<string>('')
  const [selectedMethodFilter, setSelectedMethodFilter] = useState<string>('')
  const [batches, setBatches] = useState<ReceiptBatchSummary[]>([])

  useEffect(() => {
    let active = true
    listReceiptBatches()
      .then(data => {
        if (active) setBatches(data)
      })
      .catch(() => {
        // Non-blocking: batch history is supplementary in Analytics
      })
    return () => {
      active = false
    }
  }, [])

  const availableMethods = useMemo(() => {
    const set = new Set<string>()
    for (const tx of transactions) {
      if (tx.payment_method && tx.payment_method.trim()) {
        set.add(tx.payment_method.trim())
      }
    }
    return Array.from(set).sort()
  }, [transactions])

  const filteredReceipts = useMemo(() => {
    if (!selectedCategoryFilter) return receipts
    if (selectedCategoryFilter === 'uncategorized') {
      return receipts.filter(r => r.category_id === null)
    }
    const catId = Number(selectedCategoryFilter)
    return receipts.filter(r => r.category_id === catId)
  }, [receipts, selectedCategoryFilter])

  const filteredReceiptIds = useMemo(
    () => new Set(filteredReceipts.map(r => r.id)),
    [filteredReceipts],
  )

  const filteredTransactions = useMemo(() => {
    return transactions.filter(tx => {
      if (selectedCategoryFilter) {
        if (tx.receipt_id === null || !filteredReceiptIds.has(tx.receipt_id)) {
          return false
        }
      }
      if (selectedMethodFilter) {
        if ((tx.payment_method || '').trim().toLowerCase() !== selectedMethodFilter.toLowerCase()) {
          return false
        }
      }
      return true
    })
  }, [transactions, selectedCategoryFilter, selectedMethodFilter, filteredReceiptIds])

  const totalSpend = filteredTransactions.reduce((sum, tx) => sum + (Number(tx.amount) || 0), 0)
  const averageSpend = filteredTransactions.length > 0 ? totalSpend / filteredTransactions.length : 0
  const duplicateCount = filteredTransactions.filter(tx => tx.duplicate_status).length
  const highestAmount = receiptSummary?.highest_amount !== null && receiptSummary?.highest_amount !== undefined
    ? Number(receiptSummary.highest_amount)
    : Math.max(...filteredTransactions.map(t => Number(t.amount) || 0), 0)

  return (
    <div className="page-enter" style={{ display: 'grid', gap: '20px' }}>
      <section className="panel">
        <div className="section-heading">
          <div>
            <h2>Financial &amp; OCR Intelligence</h2>
            <p>Interactive analytics computed directly from your uploaded receipts and recorded transactions.</p>
          </div>
          <div className="row-actions">
            <select
              aria-label="Filter analytics by category"
              className="filter-input"
              value={selectedCategoryFilter}
              onChange={e => setSelectedCategoryFilter(e.target.value)}
            >
              <option value="">All categories</option>
              <option value="uncategorized">Uncategorized</option>
              {categories.map(cat => (
                <option key={cat.id} value={cat.id}>{cat.name}</option>
              ))}
            </select>
            <select
              aria-label="Filter analytics by payment method"
              className="filter-input"
              value={selectedMethodFilter}
              onChange={e => setSelectedMethodFilter(e.target.value)}
            >
              <option value="">All payment methods</option>
              {availableMethods.map(m => (
                <option key={m} value={m}>{m}</option>
              ))}
            </select>
            {(selectedCategoryFilter || selectedMethodFilter) && (
              <button
                type="button"
                className="secondary-button"
                onClick={() => {
                  setSelectedCategoryFilter('')
                  setSelectedMethodFilter('')
                }}
              >
                Reset
              </button>
            )}
          </div>
        </div>
      </section>

      <section className="stats-grid">
        <article className="stat-card featured">
          <div className="stat-top">
            <span>Filtered Transaction Volume</span>
            <span className="stat-icon crimson"><TrendingUp size={18} /></span>
          </div>
          <h2>{formatCurrency(totalSpend)}</h2>
          <p className="stat-foot">
            <span>{filteredTransactions.length} matching transactions</span>
          </p>
        </article>

        <article className="stat-card">
          <div className="stat-top">
            <span>Average Transaction</span>
            <span className="stat-icon charcoal"><Activity size={18} /></span>
          </div>
          <h2>{formatCurrency(averageSpend)}</h2>
          <p className="stat-foot">
            <span>Peak single entry: {formatCurrency(highestAmount)}</span>
          </p>
        </article>

        <article className="stat-card">
          <div className="stat-top">
            <span>Unique Payers / Donors</span>
            <span className="stat-icon emerald"><Users size={18} /></span>
          </div>
          <h2>{receiptSummary?.unique_donors ?? 0}</h2>
          <p className="stat-foot">
            <span>Across {receipts.length} uploaded documents</span>
          </p>
        </article>

        <article className="stat-card">
          <div className="stat-top">
            <span>Potential Duplicates</span>
            <span className="stat-icon amber"><ShieldAlert size={18} /></span>
          </div>
          <h2>{duplicateCount}</h2>
          <p className="stat-foot">
            <span>{duplicateCount === 0 ? 'All transactions unique' : 'Flagged for audit review'}</span>
          </p>
        </article>
      </section>

      <div className="analytics-grid">
        <MonthlyExpenseChart transactions={filteredTransactions} />
        <OcrStatisticsPanel receipts={filteredReceipts} />
      </div>

      <div className="analytics-grid-equal">
        <PaymentTrendsChart transactions={filteredTransactions} />
        <CategoryDistributionChart receipts={filteredReceipts} categories={categories} />
      </div>

      <section className="panel receipts-panel">
        <div className="section-heading">
          <div>
            <h2>Recent Processing Batches &amp; Pending Receipts</h2>
            <p>Monitor multi-receipt OCR batches and jump directly into review.</p>
          </div>
          <span className="period-tag tabular-nums">
            <Layers size={11} style={{ display: 'inline', marginRight: '5px' }} />
            {batches.length} batch{batches.length === 1 ? '' : 'es'}
          </span>
        </div>

        <div className="table-wrapper" style={{ marginTop: '14px' }}>
          <table>
            <thead>
              <tr>
                <th>BATCH ID</th>
                <th>CREATED</th>
                <th>RECEIPTS</th>
                <th>STATUS</th>
                <th>CONSOLIDATED REPORT</th>
              </tr>
            </thead>
            <tbody>
              {batches.slice(0, 8).map(batch => (
                <tr key={batch.batch_id}>
                  <td><code style={{ color: '#ff6b70', fontSize: '12px' }}>{batch.batch_id.slice(0, 12)}…</code></td>
                  <td>{new Date(batch.created_at).toLocaleString('en-IN')}</td>
                  <td className="tabular-nums">{batch.receipt_count}</td>
                  <td>
                    <span className={`status-badge ${batch.processing_status === 'processed' || batch.processing_status === 'completed' ? 'verified' : 'pending'}`}>
                      <span />{batch.processing_status}
                    </span>
                  </td>
                  <td>{batch.report_available ? 'Available' : 'Not generated'}</td>
                </tr>
              ))}
              {batches.length === 0 && (
                <tr>
                  <td colSpan={5} className="empty-state">No bulk upload batches recorded yet.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {filteredReceipts.some(r => r.processing_status !== 'processed') && (
          <div style={{ padding: '16px 4px 18px', borderTop: '1px solid rgba(255,255,255,0.06)', marginTop: '8px', display: 'flex', flexWrap: 'wrap', gap: '8px', alignItems: 'center' }}>
            <span style={{ fontSize: '12px', color: '#a1a1aa' }}>Quick review unverified receipts:</span>
            {filteredReceipts
              .filter(r => r.processing_status !== 'processed')
              .slice(0, 4)
              .map(r => (
                <button
                  key={r.id}
                  type="button"
                  className="secondary-button"
                  style={{ padding: '6px 10px', fontSize: '11.5px' }}
                  onClick={() => onOpenReceiptReview(r.id)}
                >
                  Review {r.original_filename}
                </button>
              ))}
          </div>
        )}
      </section>
    </div>
  )
}

export default AnalyticsView
