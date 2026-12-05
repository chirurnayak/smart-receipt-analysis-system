import { Clock3, FileCheck2, IndianRupee, Receipt as ReceiptIcon, ArrowUpRight } from 'lucide-react'
import {
  CategoryDistributionChart,
  MonthlyExpenseChart,
  OcrStatisticsPanel,
  PaymentTrendsChart,
} from './AnalyticsCharts'
import type { Receipt, ReceiptCategory, ReceiptFilterSummary, Transaction } from '../services/backend'

const formatCurrency = (amount: number) =>
  new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 2,
  }).format(amount)

interface DashboardOverviewProps {
  receipts: Receipt[]
  categories: ReceiptCategory[]
  transactions: Transaction[]
  receiptSummary: ReceiptFilterSummary | null
  loading: boolean
  onNavigate: (page: string) => void
}

function DashboardOverview({
  receipts,
  categories,
  transactions,
  receiptSummary,
  loading,
  onNavigate,
}: DashboardOverviewProps) {
  const totalReceipts = receipts.length
  const processedCount = receipts.filter(r => r.processing_status === 'processed').length
  const failedCount = receipts.filter(r => r.processing_status === 'failed').length
  const pendingCount = totalReceipts - processedCount
  const ocrSuccessRate = totalReceipts > 0 ? Math.round((processedCount / totalReceipts) * 100) : 0

  const transactionTotal = transactions.reduce((sum, tx) => sum + (Number(tx.amount) || 0), 0)
  const extractedSummaryTotal = Number(receiptSummary?.total_amount || 0)
  const displayedAmount = transactionTotal > 0 ? transactionTotal : extractedSummaryTotal

  if (loading && totalReceipts === 0 && transactions.length === 0) {
    return (
      <>
        <div className="stats-grid">
          {[0, 1, 2, 3].map(idx => (
            <div key={idx} className="skeleton-block" style={{ height: '136px' }} />
          ))}
        </div>
        <div className="analytics-grid">
          <div className="skeleton-block" style={{ height: '300px' }} />
          <div className="skeleton-block" style={{ height: '300px' }} />
        </div>
      </>
    )
  }

  return (
    <>
      <section className="stats-grid">
        <article className="stat-card featured">
          <div className="stat-top">
            <span>Total Receipts</span>
            <span className="stat-icon crimson">
              <ReceiptIcon size={18} />
            </span>
          </div>
          <h2>{totalReceipts}</h2>
          <p className="stat-foot">
            <span>{categories.length} active categories</span>
            <span className="stat-pill crimson">{processedCount} processed</span>
          </p>
        </article>

        <article className="stat-card">
          <div className="stat-top">
            <span>Total Transaction Amount</span>
            <span className="stat-icon charcoal">
              <IndianRupee size={18} />
            </span>
          </div>
          <h2>{formatCurrency(displayedAmount)}</h2>
          <p className="stat-foot">
            <span>{transactions.length} recorded payment{transactions.length === 1 ? '' : 's'}</span>
            {receiptSummary && Number(receiptSummary.unique_donors) > 0 && (
              <span className="stat-pill">{receiptSummary.unique_donors} payers</span>
            )}
          </p>
        </article>

        <article className="stat-card">
          <div className="stat-top">
            <span>Successful OCR Extractions</span>
            <span className="stat-icon emerald">
              <FileCheck2 size={18} />
            </span>
          </div>
          <h2>{processedCount}</h2>
          <p className="stat-foot">
            <span>Extraction completion</span>
            <span className="stat-pill emerald">{ocrSuccessRate}% rate</span>
          </p>
        </article>

        <article
          className="stat-card"
          style={{ cursor: 'pointer' }}
          onClick={() => onNavigate(pendingCount > 0 ? 'OCR Review' : 'All Receipts')}
        >
          <div className="stat-top">
            <span>Pending Reviews</span>
            <span className="stat-icon amber">
              <Clock3 size={18} />
            </span>
          </div>
          <h2>{pendingCount}</h2>
          <p className="stat-foot">
            <span>{failedCount > 0 ? `${failedCount} failed extraction${failedCount === 1 ? '' : 's'}` : 'Awaiting verification'}</span>
            <span className="stat-pill amber" style={{ display: 'inline-flex', alignItems: 'center', gap: '3px' }}>
              Review <ArrowUpRight size={11} />
            </span>
          </p>
        </article>
      </section>

      <div className="analytics-grid">
        <MonthlyExpenseChart transactions={transactions} />
        <OcrStatisticsPanel receipts={receipts} onOpenReview={() => onNavigate('OCR Review')} />
      </div>

      <div className="analytics-grid-equal">
        <PaymentTrendsChart transactions={transactions} />
        <CategoryDistributionChart receipts={receipts} categories={categories} />
      </div>
    </>
  )
}

export default DashboardOverview
