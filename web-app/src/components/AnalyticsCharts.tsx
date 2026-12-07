import { useMemo, useState } from 'react'
import { BarChart3, CheckCircle2, CreditCard, PieChart, Sparkles } from 'lucide-react'
import type { Receipt, ReceiptCategory, Transaction } from '../services/backend'

const formatCurrency = (amount: number) =>
  new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 2,
  }).format(amount)

const formatCompactCurrency = (amount: number) =>
  new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    notation: amount >= 100000 ? 'compact' : 'standard',
    maximumFractionDigits: amount >= 100000 ? 1 : 0,
  }).format(amount)

interface MonthlyBucket {
  key: string
  label: string
  total: number
  count: number
}

export function MonthlyExpenseChart({ transactions }: { transactions: Transaction[] }) {
  const [hoveredIndex, setHoveredIndex] = useState<number | null>(null)

  const buckets = useMemo<MonthlyBucket[]>(() => {
    const map = new Map<string, MonthlyBucket>()
    for (const tx of transactions) {
      const date = new Date(tx.transaction_date)
      if (Number.isNaN(date.getTime())) continue
      const key = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}`
      const label = date.toLocaleDateString('en-IN', { month: 'short', year: '2-digit' })
      const amount = Number(tx.amount) || 0
      const current = map.get(key)
      if (current) {
        current.total += amount
        current.count += 1
      } else {
        map.set(key, { key, label, total: amount, count: 1 })
      }
    }
    return Array.from(map.values())
      .sort((a, b) => a.key.localeCompare(b.key))
      .slice(-8)
  }, [transactions])

  const maxTotal = useMemo(
    () => Math.max(...buckets.map(b => b.total), 1),
    [buckets],
  )

  const totalWindowSpend = useMemo(
    () => buckets.reduce((sum, b) => sum + b.total, 0),
    [buckets],
  )

  return (
    <section className="panel">
      <div className="section-heading">
        <div>
          <h2>Monthly Expense Analysis</h2>
          <p>Recorded transaction volume grouped by month</p>
        </div>
        <span className="period-tag tabular-nums">
          {buckets.length > 0 ? `${buckets.length} mo · ${formatCompactCurrency(totalWindowSpend)}` : 'No period data'}
        </span>
      </div>

      {buckets.length === 0 ? (
        <div className="chart-surface empty-state">
          <BarChart3 size={28} style={{ margin: '0 auto 10px', opacity: 0.45 }} />
          <div>No transactions recorded yet. Add a transaction or run OCR to populate monthly expenses.</div>
        </div>
      ) : (
        <div className="chart-surface">
          <div style={{ position: 'relative', height: '220px', display: 'flex', alignItems: 'flex-end', gap: '12px', paddingTop: '28px' }}>
            {/* Horizontal grid lines */}
            <div style={{ position: 'absolute', inset: '28px 0 28px 0', pointerEvents: 'none', display: 'flex', flexDirection: 'column', justifyContent: 'space-between' }}>
              {[1, 0.5, 0].map(ratio => (
                <div
                  key={ratio}
                  style={{
                    borderBottom: '1px dashed rgba(140, 115, 80, 0.18)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'flex-start',
                  }}
                >
                  <span style={{ fontSize: '10px', color: '#8C7350', transform: 'translateY(-8px)', fontVariantNumeric: 'tabular-nums' }}>
                    {formatCompactCurrency(maxTotal * ratio)}
                  </span>
                </div>
              ))}
            </div>

            <div style={{ position: 'relative', zIndex: 1, flex: 1, height: '100%', display: 'flex', alignItems: 'flex-end', gap: '10px', paddingLeft: '48px' }}>
              {buckets.map((bucket, idx) => {
                const heightPct = Math.max(8, Math.round((bucket.total / maxTotal) * 100))
                const isHovered = hoveredIndex === idx
                return (
                  <div
                    key={bucket.key}
                    onMouseEnter={() => setHoveredIndex(idx)}
                    onMouseLeave={() => setHoveredIndex(null)}
                    style={{
                      flex: 1,
                      minWidth: 0,
                      height: '100%',
                      display: 'flex',
                      flexDirection: 'column',
                      alignItems: 'center',
                      justifyContent: 'flex-end',
                      position: 'relative',
                      cursor: 'pointer',
                    }}
                  >
                    {isHovered && (
                      <div
                        className="chart-tooltip"
                        style={{
                          position: 'absolute',
                          bottom: `calc(${heightPct}% + 26px)`,
                          zIndex: 10,
                          whiteSpace: 'nowrap',
                        }}
                      >
                        <div style={{ fontSize: '11px', color: '#6E5A3E' }}>{bucket.label}</div>
                        <div className="tabular-nums" style={{ fontSize: '13px', fontWeight: 700, color: '#3B2F20' }}>
                          {formatCurrency(bucket.total)}
                        </div>
                        <div style={{ fontSize: '10.5px', color: '#8C7350' }}>
                          {bucket.count} transaction{bucket.count === 1 ? '' : 's'}
                        </div>
                      </div>
                    )}

                    <div
                      style={{
                        width: '100%',
                        maxWidth: '42px',
                        height: 'calc(100% - 28px)',
                        display: 'flex',
                        alignItems: 'flex-end',
                        justifyContent: 'center',
                      }}
                    >
                      <div
                        style={{
                          width: '100%',
                          height: `${heightPct}%`,
                          borderRadius: '8px 8px 3px 3px',
                          background: isHovered
                            ? 'linear-gradient(180deg, #8C7350 0%, #C0A24A 100%)'
                            : 'linear-gradient(180deg, #C0A24A 0%, #8C7350 100%)',
                          boxShadow: isHovered
                            ? '0 0 20px rgba(192, 162, 74, 0.45), 0 1px 0 rgba(140, 115, 80, 0.40) inset'
                            : '0 4px 12px rgba(59, 47, 32, 0.10), 0 1px 0 rgba(140, 115, 80, 0.40) inset',
                          transition: 'all 0.2s cubic-bezier(0.22, 1, 0.36, 1)',
                          transform: isHovered ? 'translateY(-2px)' : 'none',
                        }}
                      />
                    </div>
                    <span
                      style={{
                        marginTop: '8px',
                        fontSize: '11px',
                        fontWeight: isHovered ? 700 : 500,
                        color: isHovered ? '#3B2F20' : '#6E5A3E',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {bucket.label}
                    </span>
                  </div>
                )
              })}
            </div>
          </div>
        </div>
      )}
    </section>
  )
}

export function PaymentTrendsChart({ transactions }: { transactions: Transaction[] }) {
  const methods = useMemo(() => {
    const map = new Map<string, { label: string; count: number; total: number }>()
    for (const tx of transactions) {
      const raw = (tx.payment_method || 'Unspecified').trim() || 'Unspecified'
      const key = raw.toLowerCase()
      const amount = Number(tx.amount) || 0
      const current = map.get(key)
      if (current) {
        current.count += 1
        current.total += amount
      } else {
        map.set(key, { label: raw, count: 1, total: amount })
      }
    }
    return Array.from(map.values()).sort((a, b) => b.total - a.total || b.count - a.count)
  }, [transactions])

  const totalAmount = useMemo(
    () => methods.reduce((sum, item) => sum + item.total, 0),
    [methods],
  )

  const recentTrendPoints = useMemo(() => {
    const ordered = [...transactions]
      .filter(t => !Number.isNaN(new Date(t.transaction_date).getTime()))
      .sort((a, b) => new Date(a.transaction_date).getTime() - new Date(b.transaction_date).getTime())
      .slice(-14)
    return ordered.map(t => ({
      id: t.id,
      amount: Number(t.amount) || 0,
      date: new Date(t.transaction_date).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }),
    }))
  }, [transactions])

  const sparklinePath = useMemo(() => {
    if (recentTrendPoints.length < 2) return null
    const maxVal = Math.max(...recentTrendPoints.map(p => p.amount), 1)
    const width = 320
    const height = 56
    const step = width / (recentTrendPoints.length - 1)
    const coords = recentTrendPoints.map((pt, idx) => ({
      x: idx * step,
      y: height - 6 - ((pt.amount / maxVal) * (height - 14)),
    }))
    const line = coords.map((pt, idx) => `${idx === 0 ? 'M' : 'L'} ${pt.x.toFixed(1)} ${pt.y.toFixed(1)}`).join(' ')
    const area = `${line} L ${width} ${height} L 0 ${height} Z`
    return { line, area, coords, width, height }
  }, [recentTrendPoints])

  const barColors = ['#C0A24A', '#8C7350', '#8C7350', '#8C7350', '#A68938']

  return (
    <section className="panel">
      <div className="section-heading">
        <div>
          <h2>Payment Trends</h2>
          <p>Distribution by payment channel &amp; recent velocity</p>
        </div>
        <span className="period-tag tabular-nums">{transactions.length} txns</span>
      </div>

      {transactions.length === 0 ? (
        <div className="chart-surface empty-state">
          <CreditCard size={28} style={{ margin: '0 auto 10px', opacity: 0.45 }} />
          <div>No payment methods recorded yet.</div>
        </div>
      ) : (
        <div className="chart-surface" style={{ display: 'grid', gap: '16px' }}>
          {sparklinePath && (
            <div style={{ borderBottom: '1px solid rgba(140, 115, 80, 0.15)', paddingBottom: '12px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11px', color: '#6E5A3E', marginBottom: '6px' }}>
                <span>Recent transaction amounts ({recentTrendPoints.length} latest)</span>
                <span className="tabular-nums" style={{ color: '#8C7350', fontWeight: 600 }}>
                  {recentTrendPoints[0]?.date} – {recentTrendPoints[recentTrendPoints.length - 1]?.date}
                </span>
              </div>
              <svg viewBox={`0 0 ${sparklinePath.width} ${sparklinePath.height}`} style={{ width: '100%', height: '58px', overflow: 'visible' }}>
                <defs>
                  <linearGradient id="crimsonAreaGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#C0A24A" stopOpacity="0.35" />
                    <stop offset="100%" stopColor="#C0A24A" stopOpacity="0.0" />
                  </linearGradient>
                </defs>
                <path d={sparklinePath.area} fill="url(#crimsonAreaGrad)" />
                <path d={sparklinePath.line} fill="none" stroke="#8C7350" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
                {sparklinePath.coords.map((pt, i) => (
                  <circle key={i} cx={pt.x} cy={pt.y} r="2.6" fill="#3B2F20" stroke="#C0A24A" strokeWidth="1.5" />
                ))}
              </svg>
            </div>
          )}

          <div style={{ display: 'grid', gap: '11px' }}>
            {methods.slice(0, 5).map((method, idx) => {
              const share = totalAmount > 0 ? Math.round((method.total / totalAmount) * 100) : Math.round((method.count / transactions.length) * 100)
              return (
                <div key={method.label} style={{ display: 'grid', gap: '5px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '12px' }}>
                    <span style={{ color: '#3B2F20', fontWeight: 600 }}>{method.label}</span>
                    <span className="tabular-nums" style={{ color: '#6E5A3E', fontSize: '11.5px' }}>
                      <strong style={{ color: '#3B2F20' }}>{formatCurrency(method.total)}</strong> · {method.count} ({share}%)
                    </span>
                  </div>
                  <div style={{ height: '7px', borderRadius: '999px', background: 'rgba(140, 115, 80, 0.15)', overflow: 'hidden' }}>
                    <div
                      style={{
                        width: `${Math.max(4, share)}%`,
                        height: '100%',
                        borderRadius: '999px',
                        background: barColors[idx % barColors.length],
                        transition: 'width 0.35s ease',
                      }}
                    />
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      )}
    </section>
  )
}

export function CategoryDistributionChart({
  receipts,
  categories,
}: {
  receipts: Receipt[]
  categories: ReceiptCategory[]
}) {
  const distribution = useMemo(() => {
    const colorMap = new Map(categories.map(c => [c.id, c.color || '#C0A24A']))
    const counts = new Map<string, { label: string; count: number; color: string }>()
    for (const r of receipts) {
      const key = r.category_id ? String(r.category_id) : 'uncategorized'
      const label = r.category_name || 'Uncategorized'
      const color = r.category_id ? (colorMap.get(r.category_id) || '#C0A24A') : '#A68938'
      const cur = counts.get(key)
      if (cur) cur.count += 1
      else counts.set(key, { label, count: 1, color })
    }
    return Array.from(counts.values()).sort((a, b) => b.count - a.count)
  }, [receipts, categories])

  const total = receipts.length
  const radius = 50
  const circumference = 2 * Math.PI * radius
  const segments = useMemo(() => {
    if (total === 0) return []
    return distribution.reduce<Array<{ label: string; count: number; color: string; dash: number; offset: number }>>(
      (acc, item) => {
        const previousLen = acc.reduce((sum, seg) => sum + seg.dash, 0)
        const dash = (item.count / total) * circumference
        acc.push({
          ...item,
          dash,
          offset: -previousLen,
        })
        return acc
      },
      [],
    )
  }, [distribution, total, circumference])

  return (
    <section className="panel">
      <div className="section-heading">
        <div>
          <h2>Receipt Category Distribution</h2>
          <p>Uploaded receipts segmented by category</p>
        </div>
        <span className="period-tag tabular-nums">{categories.length} categories</span>
      </div>

      {total === 0 ? (
        <div className="chart-surface empty-state">
          <PieChart size={28} style={{ margin: '0 auto 10px', opacity: 0.45 }} />
          <div>Upload receipts to visualize category distribution.</div>
        </div>
      ) : (
        <div className="chart-surface" style={{ display: 'flex', alignItems: 'center', gap: '20px', flexWrap: 'wrap' }}>
          <div style={{ position: 'relative', width: '132px', height: '132px', flexShrink: 0, margin: '0 auto' }}>
            <svg viewBox="0 0 132 132" style={{ width: '132px', height: '132px', transform: 'rotate(-90deg)' }}>
              <circle cx="66" cy="66" r={radius} fill="none" stroke="rgba(140, 115, 80, 0.15)" strokeWidth="14" />
              {segments.map(seg => (
                <circle
                  key={seg.label}
                  cx="66"
                  cy="66"
                  r={radius}
                  fill="none"
                  stroke={seg.color}
                  strokeWidth="14"
                  strokeDasharray={`${seg.dash} ${circumference}`}
                  strokeDashoffset={seg.offset}
                  strokeLinecap="butt"
                />
              ))}
            </svg>
            <div style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', textAlign: 'center' }}>
              <div>
                <div className="tabular-nums" style={{ fontFamily: 'var(--font-display)', fontSize: '22px', fontWeight: 800, color: '#3B2F20', lineHeight: 1 }}>
                  {total}
                </div>
                <div style={{ fontSize: '10.5px', color: '#6E5A3E', marginTop: '3px' }}>Receipts</div>
              </div>
            </div>
          </div>

          <div style={{ flex: 1, minWidth: '170px', display: 'grid', gap: '9px' }}>
            {distribution.slice(0, 6).map(item => {
              const pct = Math.round((item.count / total) * 100)
              return (
                <div key={item.label} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '10px', fontSize: '12px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', minWidth: 0 }}>
                    <span style={{ width: '10px', height: '10px', borderRadius: '3px', background: item.color, flexShrink: 0 }} />
                    <span style={{ color: '#4A3C2A', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{item.label}</span>
                  </div>
                  <span className="tabular-nums" style={{ color: '#6E5A3E', fontWeight: 600 }}>
                    {item.count} <span style={{ color: '#8C7350' }}>({pct}%)</span>
                  </span>
                </div>
              )
            })}
          </div>
        </div>
      )}
    </section>
  )
}

export function OcrStatisticsPanel({
  receipts,
  onOpenReview,
}: {
  receipts: Receipt[]
  onOpenReview?: () => void
}) {
  const total = receipts.length
  const processed = receipts.filter(r => r.processing_status === 'processed').length
  const failed = receipts.filter(r => r.processing_status === 'failed').length
  const pending = total - processed - failed
  const successRate = total > 0 ? Math.round((processed / total) * 100) : 0

  const radius = 54
  const circumference = 2 * Math.PI * radius
  const processedDash = total > 0 ? (processed / total) * circumference : 0

  return (
    <section className="panel">
      <div className="section-heading">
        <div>
          <h2>OCR Processing Statistics</h2>
          <p>Extraction pipeline status across uploaded documents</p>
        </div>
        {onOpenReview && (
          <button className="text-button" type="button" onClick={onOpenReview}>
            <Sparkles size={13} /> Open OCR Review
          </button>
        )}
      </div>

      <div className="chart-surface" style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '14px' }}>
        <div style={{ position: 'relative', width: '148px', height: '148px' }}>
          <svg viewBox="0 0 148 148" style={{ width: '148px', height: '148px', transform: 'rotate(-90deg)' }}>
            <circle cx="74" cy="74" r={radius} fill="none" stroke="rgba(140, 115, 80, 0.18)" strokeWidth="13" />
            <circle
              cx="74"
              cy="74"
              r={radius}
              fill="none"
              stroke="url(#ocrCrimsonGrad)"
              strokeWidth="13"
              strokeDasharray={`${processedDash} ${circumference}`}
              strokeLinecap="round"
            />
            <defs>
              <linearGradient id="ocrCrimsonGrad" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stopColor="#8C7350" />
                <stop offset="100%" stopColor="#C0A24A" />
              </linearGradient>
            </defs>
          </svg>
          <div style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', textAlign: 'center' }}>
            <div>
              <div className="tabular-nums" style={{ fontFamily: 'var(--font-display)', fontSize: '26px', fontWeight: 800, color: '#3B2F20', lineHeight: 1 }}>
                {successRate}%
              </div>
              <div style={{ fontSize: '11px', color: '#6E5A3E', marginTop: '4px', display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                <CheckCircle2 size={11} color="#15803d" /> Extracted
              </div>
            </div>
          </div>
        </div>

        <div className="status-legend" style={{ marginTop: 0 }}>
          <div><span className="legend-dot verified-dot" /> Processed <strong>{processed}</strong></div>
          <div><span className="legend-dot pending-dot" /> Pending <strong>{pending}</strong></div>
          <div><span className="legend-dot failed-dot" /> Failed <strong>{failed}</strong></div>
        </div>
      </div>
    </section>
  )
}
