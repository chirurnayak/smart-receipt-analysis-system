import { useEffect, useMemo, useState, type FormEvent } from 'react'
import AuthPanel from './components/AuthPanel'
import BulkUploadPanel from './components/BulkUploadPanel'
import CategoriesPanel from './components/CategoriesPanel'
import ReceiptReview from './components/ReceiptReview'
import TransactionEditor from './components/TransactionEditor'
import {
  AUTH_EXPIRED_EVENT,
  ACCESS_TOKEN_KEY,
  hasValidStoredToken,
} from './services/api'
import {
  createTransaction,
  assignReceiptCategory,
  deleteReceipt,
  deleteTransaction,
  downloadReceipt,
  downloadReceiptExcels,
  downloadReceiptPdfs,
  downloadReport,
  getAnalyticsSummary,
  getCategoryAnalytics,
  getCurrentUser,
  getDailyCollections,
  getErrorMessage,
  getMonthlyCollections,
  getPaymentMethods,
  listReceipts,
  listCategories,
  listTransactions,
  updateTransaction,
  updateGeminiOcrPreference,
  type CategoryAnalytics,
  type AnalyticsSummary,
  type CollectionSummary,
  type PaymentMethodSummary,
  type ReceiptCategory,
  type ReceiptFilters,
  type Receipt,
  type Transaction,
  type TransactionFilters,
  type TransactionPayload,
  type User,
} from './services/backend'
import './App.css'

const formatCurrency = (amount: number) =>
  new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 2,
  }).format(amount)

const dateBoundary = (date: string, endOfDay = false) => {
  if (!date) return undefined
  return `${date}T${endOfDay ? '23:59:59' : '00:00:00'}`
}

function emptyTransaction(receiptId: number | null = null): TransactionPayload {
  return {
    receipt_id: receiptId,
    payer_name: null,
    transaction_id: null,
    amount: '',
    transaction_date: '',
    payment_method: null,
    reference_number: null,
  }
}

function App() {
  const [user, setUser] = useState<User | null>(null)
  const [authChecking, setAuthChecking] = useState(() => hasValidStoredToken())
  const [receipts, setReceipts] = useState<Receipt[]>([])
  const [receiptSearchResults, setReceiptSearchResults] = useState<Receipt[] | null>(null)
  const [receiptFiltersApplied, setReceiptFiltersApplied] = useState<ReceiptFilters>({})
  const [categories, setCategories] = useState<ReceiptCategory[]>([])
  const [categoryAnalytics, setCategoryAnalytics] = useState<CategoryAnalytics[]>([])
  const [categoryFilterDraft, setCategoryFilterDraft] = useState<ReceiptFilters>({})
  const [categoryFiltersApplied, setCategoryFiltersApplied] = useState<ReceiptFilters>({})
  const [transactions, setTransactions] = useState<Transaction[]>([])
  const [summary, setSummary] = useState<AnalyticsSummary | null>(null)
  const [paymentMethods, setPaymentMethods] = useState<PaymentMethodSummary[]>([])
  const [dailyCollections, setDailyCollections] = useState<CollectionSummary[]>([])
  const [monthlyCollections, setMonthlyCollections] = useState<CollectionSummary[]>([])
  const [activePage, setActivePage] = useState(() => sessionStorage.getItem('receiptiq_active_page') || 'Dashboard')
  const [payerSearch, setPayerSearch] = useState('')
  const [transactionIdSearch, setTransactionIdSearch] = useState('')
  const [paymentMethodFilter, setPaymentMethodFilter] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [amountMin, setAmountMin] = useState('')
  const [amountMax, setAmountMax] = useState('')
  const [threshold, setThreshold] = useState('')
  const [page, setPage] = useState(1)
  const [receiptFilters, setReceiptFilters] = useState<ReceiptFilters>({})
  const [selectedReceiptForReview, setSelectedReceiptForReview] = useState<number | null>(() => {
    const saved = sessionStorage.getItem('receiptiq_review_receipt_id')
    const parsed = saved ? Number(saved) : NaN
    return Number.isFinite(parsed) && parsed > 0 ? parsed : null
  })
  const [selectedReceiptIds, setSelectedReceiptIds] = useState<number[]>([])
  const [includeRawPdfText, setIncludeRawPdfText] = useState(false)
  const [draft, setDraft] = useState<TransactionPayload | null>(null)
  const [editingTransactionId, setEditingTransactionId] = useState<number | null>(null)
  const [error, setError] = useState('')
  const [dataLoading, setDataLoading] = useState(false)
  const [actionLoading, setActionLoading] = useState('')
  const [formLoading, setFormLoading] = useState(false)
  const [refreshVersion, setRefreshVersion] = useState(0)

  useEffect(() => {
    function handleAuthExpired() {
      localStorage.removeItem(ACCESS_TOKEN_KEY)
      setUser(null)
      setReceipts([])
      setReceiptSearchResults(null)
      setCategories([])
      setCategoryAnalytics([])
      setTransactions([])
      setSummary(null)
      setPaymentMethods([])
      setDailyCollections([])
      setMonthlyCollections([])
      setSelectedReceiptForReview(null)
      setSelectedReceiptIds([])
      setDraft(null)
      setEditingTransactionId(null)
      setError('Your session expired. Please sign in again.')
    }

    window.addEventListener(AUTH_EXPIRED_EVENT, handleAuthExpired)
    return () => window.removeEventListener(AUTH_EXPIRED_EVENT, handleAuthExpired)
  }, [])

  const transactionFilters = useMemo<TransactionFilters>(() => ({
    payer_name: payerSearch.trim() || undefined,
    transaction_id: transactionIdSearch.trim() || undefined,
    date_from: dateBoundary(dateFrom),
    date_to: dateBoundary(dateTo, true),
    amount_min: amountMin || undefined,
    amount_max: amountMax || undefined,
    payment_method: paymentMethodFilter || undefined,
    page,
    page_size: 20,
  }), [payerSearch, transactionIdSearch, dateFrom, dateTo, amountMin, amountMax, paymentMethodFilter, page])

  useEffect(() => {
    sessionStorage.setItem('receiptiq_active_page', activePage)
  }, [activePage])

  useEffect(() => {
    if (selectedReceiptForReview !== null) {
      sessionStorage.setItem('receiptiq_review_receipt_id', String(selectedReceiptForReview))
    } else {
      sessionStorage.removeItem('receiptiq_review_receipt_id')
    }
  }, [selectedReceiptForReview])

  useEffect(() => {
    if (!hasValidStoredToken()) {
      return
    }

    let active = true
    getCurrentUser()
      .then(currentUser => {
        if (active) setUser(currentUser)
      })
      .catch(requestError => {
        if (active) {
          setError(getErrorMessage(requestError, 'Could not verify your saved session. Please sign in.'))
        }
      })
      .finally(() => {
        if (active) setAuthChecking(false)
      })
    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    if (!user) return
    let active = true
    const dateFilters = {
      date_from: dateBoundary(dateFrom),
      date_to: dateBoundary(dateTo, true),
    }
    const timeout = window.setTimeout(() => {
      setDataLoading(true)
      Promise.all([
        listReceipts(),
        listCategories(),
        getAnalyticsSummary({ ...dateFilters, threshold: threshold || '0' }),
        getPaymentMethods(dateFilters),
        getDailyCollections(dateFilters),
        getMonthlyCollections(dateFilters),
        getCategoryAnalytics({ ...dateFilters, ...categoryFiltersApplied }),
      ])
        .then(([receiptData, categoryData, analyticsData, methods, daily, monthly, categoryStats]) => {
          if (!active) return
          setReceipts(receiptData)
          setCategories(categoryData)
          setSummary(analyticsData)
          setPaymentMethods(methods)
          setDailyCollections(daily)
          setMonthlyCollections(monthly)
          setCategoryAnalytics(categoryStats)
        })
        .catch(requestError => {
          if (active) setError(getErrorMessage(requestError, 'Could not load your account data.'))
        })
        .finally(() => {
          if (active) setDataLoading(false)
        })
    }, 0)
    return () => {
      active = false
      window.clearTimeout(timeout)
    }
  }, [user, dateFrom, dateTo, threshold, refreshVersion, categoryFiltersApplied])

  useEffect(() => {
    if (!user) return
    let active = true
    const timeout = window.setTimeout(() => {
      setDataLoading(true)
      listTransactions(transactionFilters)
        .then(data => {
          if (active) setTransactions(data)
        })
        .catch(requestError => {
          if (active) setError(getErrorMessage(requestError, 'Could not load transactions.'))
        })
        .finally(() => {
          if (active) setDataLoading(false)
        })
    }, 250)
    return () => {
      active = false
      window.clearTimeout(timeout)
    }
  }, [user, transactionFilters, refreshVersion])

  const total = Number(summary?.total_amount || 0)
  const transactionCount = summary?.transaction_count || 0
  const processedReceipts = receipts.filter(receipt => receipt.processing_status === 'processed').length
  const pendingReceipts = receipts.filter(receipt => receipt.processing_status !== 'processed').length
  const isReceiptPage = activePage === 'All Receipts'

  const filteredReceipts = useMemo(() => (receiptSearchResults || receipts).filter(receipt =>
    receipt.original_filename.toLowerCase().includes(payerSearch.toLowerCase()),
  ), [receipts, receiptSearchResults, payerSearch])

  const navigation = [
    { name: 'Dashboard', icon: '▦' },
    { name: 'Upload Receipt', icon: '⇧' },
    { name: 'All Receipts', icon: '▤' },
    { name: 'Categories', icon: '◉' },
    { name: 'OCR Review', icon: '⌕' },
    { name: 'Analytics', icon: '◫' },
    { name: 'Reports', icon: '▧' },
  ]

  function openTransactionForm(receiptId: number | null = null) {
    setEditingTransactionId(null)
    setDraft(emptyTransaction(receiptId))
    setError('')
  }

  function closeTransactionForm() {
    setDraft(null)
    setEditingTransactionId(null)
    setError('')
  }

  function openReceiptReview(receiptId: number) {
    setSelectedReceiptForReview(receiptId)
    setActivePage('OCR Review')
    closeTransactionForm()
  }

  async function changeGeminiOcrPreference(enabled: boolean) {
    setActionLoading('gemini-preference')
    setError('')
    try {
      setUser(await updateGeminiOcrPreference(enabled))
    } catch (preferenceError) {
      setError(getErrorMessage(preferenceError, 'Could not update the cloud OCR preference.'))
    } finally {
      setActionLoading('')
    }
  }

  async function applyReceiptFilters() {
    setDataLoading(true)
    setError('')
    try {
      setReceiptSearchResults(await listReceipts(receiptFilters))
      setReceiptFiltersApplied({ ...receiptFilters })
    } catch (filterError) {
      setError(getErrorMessage(filterError, 'Could not filter receipts.'))
    } finally {
      setDataLoading(false)
    }
  }

  function clearReceiptFilters() {
    setReceiptFilters({})
    setReceiptFiltersApplied({})
    setPayerSearch('')
    setReceiptSearchResults(null)
  }

  async function changeReceiptCategory(receiptId: number, value: string) {
    setActionLoading(`category-${receiptId}`)
    setError('')
    try {
      await assignReceiptCategory(receiptId, value ? Number(value) : null)
      setRefreshVersion(current => current + 1)
      if (receiptSearchResults !== null) await applyReceiptFilters()
    } catch (categoryError) {
      setError(getErrorMessage(categoryError, 'Could not update receipt category.'))
    } finally {
      setActionLoading('')
    }
  }

  function updateReceiptSelection(receiptId: number, selected: boolean) {
    setSelectedReceiptIds(current => selected
      ? [...new Set([...current, receiptId])]
      : current.filter(id => id !== receiptId))
  }

  function updateVisibleReceiptSelection(selected: boolean) {
    setSelectedReceiptIds(current => selected
      ? [...new Set([...current, ...filteredReceipts.map(receipt => receipt.id)])]
      : current.filter(id => !filteredReceipts.some(receipt => receipt.id === id)))
  }

  async function handleSaveTransaction(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!draft) return
    setFormLoading(true)
    setError('')
    const payload = {
      ...draft,
      payer_name: draft.payer_name?.trim() || null,
      transaction_id: draft.transaction_id?.trim() || null,
      payment_method: draft.payment_method?.trim() || null,
      reference_number: draft.reference_number?.trim() || null,
    }
    try {
      if (editingTransactionId !== null) {
        await updateTransaction(editingTransactionId, payload)
      } else {
        await createTransaction(payload)
      }
      closeTransactionForm()
      setPage(1)
      setRefreshVersion(value => value + 1)
      setActivePage('Analytics')
    } catch (saveError) {
      setError(getErrorMessage(saveError, 'Could not save this transaction.'))
    } finally {
      setFormLoading(false)
    }
  }

  function handleEditTransaction(transaction: Transaction) {
    setEditingTransactionId(transaction.id)
    setDraft({
      receipt_id: transaction.receipt_id,
      payer_name: transaction.payer_name,
      transaction_id: transaction.transaction_id,
      amount: String(transaction.amount),
      transaction_date: transaction.transaction_date.slice(0, 16),
      payment_method: transaction.payment_method,
      reference_number: transaction.reference_number,
    })
    setError('')
  }

  async function handleDeleteTransaction(transaction: Transaction) {
    if (!window.confirm(`Delete transaction ${transaction.transaction_id || transaction.id}?`)) return
    setActionLoading(`delete-transaction-${transaction.id}`)
    setError('')
    try {
      await deleteTransaction(transaction.id)
      setRefreshVersion(value => value + 1)
    } catch (deleteError) {
      setError(getErrorMessage(deleteError, 'Could not delete this transaction.'))
    } finally {
      setActionLoading('')
    }
  }

  async function handleDeleteReceipt(receipt: Receipt) {
    if (!window.confirm(`Delete receipt "${receipt.original_filename}"?`)) return
    setActionLoading(`delete-receipt-${receipt.id}`)
    setError('')
    try {
      await deleteReceipt(receipt.id)
      setSelectedReceiptIds(current => current.filter(id => id !== receipt.id))
      setRefreshVersion(value => value + 1)
    } catch (deleteError) {
      setError(getErrorMessage(deleteError, 'Could not delete this receipt. It may still be linked to transactions.'))
    } finally {
      setActionLoading('')
    }
  }

  async function handleDownloadReceipt(receipt: Receipt) {
    setActionLoading(`download-${receipt.id}`)
    setError('')
    try {
      await downloadReceipt(receipt)
    } catch (downloadError) {
      setError(getErrorMessage(downloadError, 'Could not download this receipt.'))
    } finally {
      setActionLoading('')
    }
  }

  async function handleExport(format: 'excel' | 'pdf') {
    setActionLoading(`export-${format}`)
    setError('')
    try {
      await downloadReport(format, {
        payer_name: payerSearch.trim() || undefined,
        transaction_id: transactionIdSearch.trim() || undefined,
        date_from: dateBoundary(dateFrom),
        date_to: dateBoundary(dateTo, true),
        amount_min: amountMin || undefined,
        amount_max: amountMax || undefined,
        payment_method: paymentMethodFilter || undefined,
      })
    } catch (exportError) {
      setError(getErrorMessage(exportError, `Could not create the ${format.toUpperCase()} report.`))
    } finally {
      setActionLoading('')
    }
  }

  async function handleExportReceiptPdfs() {
    if (selectedReceiptIds.length === 0) return
    setActionLoading('export-receipts-pdf')
    setError('')
    try {
      await downloadReceiptPdfs(selectedReceiptIds, includeRawPdfText)
    } catch (exportError) {
      setError(getErrorMessage(exportError, 'Could not export the selected receipt documents.'))
    } finally {
      setActionLoading('')
    }
  }

  async function handleExportFilteredReceipts(format: 'pdf' | 'excel') {
    if (filteredReceipts.length === 0) return
    setActionLoading(`export-filtered-${format}`)
    setError('')
    try {
      const ids = filteredReceipts.map(receipt => receipt.id)
      if (format === 'pdf') await downloadReceiptPdfs(ids, includeRawPdfText, receiptFiltersApplied)
      else await downloadReceiptExcels(ids, includeRawPdfText, receiptFiltersApplied)
    } catch (exportError) {
      setError(getErrorMessage(exportError, `Could not export the filtered receipts as ${format.toUpperCase()}.`))
    } finally {
      setActionLoading('')
    }
  }

  async function handleExportCategory(categoryId: number, format: 'pdf' | 'excel') {
    setActionLoading(`export-category-${categoryId}-${format}`)
    setError('')
    try {
      const scope = {
        ...categoryFiltersApplied,
        category_id: categoryId,
        date_from: categoryFiltersApplied.date_from || dateBoundary(dateFrom),
        date_to: categoryFiltersApplied.date_to || dateBoundary(dateTo, true),
      }
      if (format === 'pdf') await downloadReceiptPdfs([], includeRawPdfText, scope)
      else await downloadReceiptExcels([], includeRawPdfText, scope)
    } catch (exportError) {
      setError(getErrorMessage(exportError, `Could not export the category ${format.toUpperCase()} report.`))
    } finally {
      setActionLoading('')
    }
  }

  async function handleExportReceiptExcels() {
    if (selectedReceiptIds.length === 0) return
    setActionLoading('export-receipts-excel')
    setError('')
    try {
      await downloadReceiptExcels(selectedReceiptIds, includeRawPdfText)
    } catch (exportError) {
      setError(getErrorMessage(exportError, 'Could not export the selected receipts as Excel.'))
    } finally {
      setActionLoading('')
    }
  }

  function signOut() {
    localStorage.removeItem(ACCESS_TOKEN_KEY)
    setUser(null)
    setReceipts([])
    setReceiptSearchResults(null)
    setCategories([])
    setCategoryAnalytics([])
    setTransactions([])
    setSelectedReceiptForReview(null)
    setSelectedReceiptIds([])
    setSummary(null)
    setPaymentMethods([])
    setDailyCollections([])
    setMonthlyCollections([])
    setError('')
    closeTransactionForm()
  }

  function handleAuthenticated(authenticatedUser: User) {
    setError('')
    setUser(authenticatedUser)
  }

  if (authChecking) {
    return <main className="auth-screen"><p>Checking your session…</p></main>
  }
  if (!user) {
    return (
      <>
        {error && <div className="app-alert" role="alert">{error}</div>}
        <AuthPanel onAuthenticated={handleAuthenticated} />
      </>
    )
  }

  const pageTitle = activePage === 'Dashboard' ? 'Dashboard' : activePage
  const maxMethodAmount = Math.max(1, ...paymentMethods.map(method => Number(method.total_amount)))
  const maxCategoryAmount = Math.max(1, ...categoryAnalytics.map(item => Number(item.total_amount)))

  return (
    <div className="app-layout">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-icon">₹</div>
          <div>
            <h2>ReceiptIQ</h2>
            <span>PAYMENT ANALYTICS</span>
          </div>
        </div>

        <div className="nav-label">WORKSPACE</div>
        <nav className="navigation">
          {navigation.map(item => (
            <button
              key={item.name}
              className={`nav-item ${activePage === item.name ? 'active' : ''}`}
              onClick={() => {
                setActivePage(item.name)
                setError('')
              }}
            >
              <span className="nav-icon">{item.icon}</span>
              {item.name}
            </button>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <div className="help-card">
            <div className="help-icon">✦</div>
            <h3>Need assistance?</h3>
            <p>Manage your receipts and financial records with ease.</p>
            <button onClick={() => setError('For account assistance, contact your system administrator.')}>Get Help →</button>
          </div>
          <div className="profile">
            <div className="avatar">{user.name.charAt(0).toUpperCase()}</div>
            <div className="profile-info">
              <strong>{user.name}</strong>
              <span>{user.email}</span>
            </div>
            <button className="profile-menu" onClick={signOut} title="Sign out" aria-label="Sign out">↪</button>
          </div>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <div className="breadcrumb">
            <span>Workspace</span><span>/</span><strong>{pageTitle}</strong>
          </div>
          <div className="topbar-right">
            <span className="date-label">
              {new Date().toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })}
            </span>
            <div className="avatar small-avatar">{user.name.charAt(0).toUpperCase()}</div>
          </div>
        </header>

        <div className="page-content">
          <section className="welcome-section">
            <div>
              <p className="eyebrow">OVERVIEW</p>
              <h1>{pageTitle === 'Dashboard' ? `Good day, ${user.name} 👋` : pageTitle}</h1>
              <p className="subtitle">
                {pageTitle === 'Dashboard'
                  ? 'Here is what is happening with your receipts today.'
                  : `Manage and monitor your ${pageTitle.toLowerCase()} efficiently.`}
              </p>
            </div>
            <button className="primary-button" onClick={() => {
              setActivePage('Upload Receipt')
              closeTransactionForm()
            }}>
              <span>＋</span> Upload Receipt
            </button>
          </section>

          {error && !draft && <div className="app-alert" role="alert">{error}</div>}
          {dataLoading && <div className="loading-message" role="status">Loading your records…</div>}

          {draft && (
            <TransactionEditor
              draft={draft}
              receipts={receipts}
              loading={formLoading}
              error={error}
              ocrResult={null}
              onChange={setDraft}
              onSave={handleSaveTransaction}
              onCancel={closeTransactionForm}
            />
          )}

          {activePage === 'Upload Receipt' ? (
            <BulkUploadPanel
              categories={categories}
              geminiOcrEnabled={user.gemini_ocr_enabled}
              preferenceSaving={actionLoading === 'gemini-preference'}
              onGeminiOcrPreferenceChange={changeGeminiOcrPreference}
              onProcessed={() => setRefreshVersion(value => value + 1)}
              onReviewReceipt={openReceiptReview}
            />
          ) : activePage === 'OCR Review' ? (
            <ReceiptReview
              key={selectedReceiptForReview ?? 'new-receipt'}
              receipts={receipts}
              initialReceiptId={selectedReceiptForReview}
              onReceiptSelected={setSelectedReceiptForReview}
              onSaved={() => setRefreshVersion(value => value + 1)}
            />
          ) : activePage === 'Categories' ? (
            <CategoriesPanel
              categories={categories}
              onChanged={() => setRefreshVersion(value => value + 1)}
            />
          ) : activePage === 'Reports' ? (
            <section className="panel report-panel">
              <div className="section-heading">
                <div>
                  <h2>Financial Reports</h2>
                  <p>Download transaction reports using the current date, amount, and payment filters.</p>
                </div>
              </div>
              <div className="report-summary">
                <div><span>Total receipts</span><strong>{receipts.length}</strong></div>
                <div><span>Total collected</span><strong>{formatCurrency(total)}</strong></div>
                <div><span>Transactions</span><strong>{transactionCount}</strong></div>
              </div>
              <div className="report-actions">
                <button className="primary-button" onClick={() => handleExport('excel')} disabled={actionLoading === 'export-excel'}>
                  {actionLoading === 'export-excel' ? 'Generating…' : '↓ Download Excel'}
                </button>
                <button className="secondary-button" onClick={() => handleExport('pdf')} disabled={actionLoading === 'export-pdf'}>
                  {actionLoading === 'export-pdf' ? 'Generating…' : '↓ Download PDF'}
                </button>
              </div>
            </section>
          ) : (
            <>
              {(activePage === 'Dashboard' || activePage === 'Analytics') && (
                <section className="stats-grid">
                  <div className="stat-card">
                    <div className="stat-top"><span>Total Payments</span><span className="stat-icon blue">₹</span></div>
                    <h2>{formatCurrency(total)}</h2>
                    <p className="stat-foot">For the selected date range</p>
                  </div>
                  <div className="stat-card">
                    <div className="stat-top"><span>Total Transactions</span><span className="stat-icon purple">▤</span></div>
                    <h2>{transactionCount}</h2>
                    <p className="stat-foot">Recorded transactions</p>
                  </div>
                  <div className="stat-card">
                    <div className="stat-top"><span>Unique Payers</span><span className="stat-icon green">✓</span></div>
                    <h2>{summary?.unique_payers || 0}</h2>
                    <p className="stat-foot">Normalized payer names</p>
                  </div>
                  <div className="stat-card">
                    <div className="stat-top"><span>Payers Above Threshold</span><span className="stat-icon orange">◷</span></div>
                    <h2>{summary?.payers_above_threshold || 0}</h2>
                    <p className="stat-foot">Threshold: {formatCurrency(Number(threshold || 0))}</p>
                  </div>
                  {activePage === 'Analytics' && (
                    <>
                      <div className="stat-card">
                        <div className="stat-top"><span>Average Payment</span><span className="stat-icon blue">↗</span></div>
                        <h2>{formatCurrency(Number(summary?.average_amount || 0))}</h2>
                        <p className="stat-foot">Per transaction</p>
                      </div>
                      <div className="stat-card">
                        <div className="stat-top"><span>Highest Payment</span><span className="stat-icon green">↑</span></div>
                        <h2>{formatCurrency(Number(summary?.highest_payment || 0))}</h2>
                        <p className="stat-foot">For the selected date range</p>
                      </div>
                      <div className="stat-card">
                        <div className="stat-top"><span>Lowest Payment</span><span className="stat-icon orange">↓</span></div>
                        <h2>{formatCurrency(Number(summary?.lowest_payment || 0))}</h2>
                        <p className="stat-foot">For the selected date range</p>
                      </div>
                    </>
                  )}
                </section>
              )}

              {activePage === 'Dashboard' && (
                <section className="analytics-grid">
                  <div className="panel chart-panel">
                    <div className="section-heading">
                      <div><h2>Payment Overview</h2><p>Collections by payment method</p></div>
                      <span className="period-tag">FILTERED</span>
                    </div>
                    <div className="bar-chart">
                      {paymentMethods.slice(0, 5).map((method, index) => {
                        const amount = Number(method.total_amount)
                        return (
                          <div className="bar-item" key={method.payment_method}>
                            <div className="bar-value">{formatCurrency(amount)}</div>
                            <div className="bar-track">
                              <div className={`bar-fill bar-${index}`} style={{ height: `${Math.max(4, (amount / maxMethodAmount) * 100)}%` }} />
                            </div>
                            <span>{method.payment_method}</span>
                          </div>
                        )
                      })}
                      {paymentMethods.length === 0 && <div className="empty-state">No payments in this date range.</div>}
                    </div>
                  </div>
                  <div className="panel breakdown-panel">
                    <div className="section-heading">
                      <div><h2>Receipt Status</h2><p>OCR processing summary</p></div>
                    </div>
                    <div className="status-circle"><div><strong>{receipts.length}</strong><span>Total</span></div></div>
                    <div className="status-legend">
                      <div><span className="legend-dot verified-dot" /> Processed <strong>{processedReceipts}</strong></div>
                      <div><span className="legend-dot pending-dot" /> Needs review <strong>{pendingReceipts}</strong></div>
                    </div>
                  </div>
                </section>
              )}

              {(activePage === 'Dashboard' || activePage === 'Analytics') && (
                <section className="panel category-analytics-panel">
                  <div className="section-heading">
                    <div><h2>Category spending</h2><p>Confirmed receipt totals only; incomplete receipts are listed separately.</p></div>
                    <button className="text-button" onClick={() => setActivePage('Categories')}>Manage categories →</button>
                  </div>
                  {activePage === 'Analytics' && (
                    <div className="category-filter-controls">
                      <select
                        aria-label="Analytics category filter"
                        value={categoryFilterDraft.uncategorized ? 'uncategorized' : categoryFilterDraft.category_id ?? ''}
                        onChange={event => setCategoryFilterDraft(current => ({
                          ...current,
                          category_id: event.target.value && event.target.value !== 'uncategorized' ? Number(event.target.value) : undefined,
                          uncategorized: event.target.value === 'uncategorized' || undefined,
                        }))}
                      >
                        <option value="">All categories</option>
                        <option value="uncategorized">Uncategorized</option>
                        {categories.map(category => <option key={category.id} value={category.id}>{category.name}</option>)}
                      </select>
                      <input className="filter-input amount-filter" type="number" min="1" max="12" placeholder="Month" value={categoryFilterDraft.month || ''} onChange={event => setCategoryFilterDraft(current => ({
                        ...current,
                        month: event.target.value ? Number(event.target.value) : undefined,
                      }))} />
                      <input className="filter-input amount-filter" type="number" min="2000" max="2100" placeholder="Year" value={categoryFilterDraft.year || ''} onChange={event => setCategoryFilterDraft(current => ({
                        ...current,
                        year: event.target.value ? Number(event.target.value) : undefined,
                      }))} />
                      <input className="filter-input amount-filter" type="number" min="0" step="0.01" placeholder="Min spend" value={categoryFilterDraft.amount_min || ''} onChange={event => setCategoryFilterDraft(current => ({
                        ...current,
                        amount_min: event.target.value || undefined,
                      }))} />
                      <input className="filter-input amount-filter" type="number" min="0" step="0.01" placeholder="Max spend" value={categoryFilterDraft.amount_max || ''} onChange={event => setCategoryFilterDraft(current => ({
                        ...current,
                        amount_max: event.target.value || undefined,
                      }))} />
                      <input className="filter-input" placeholder="Merchant" value={categoryFilterDraft.merchant || ''} onChange={event => setCategoryFilterDraft(current => ({
                        ...current,
                        merchant: event.target.value || undefined,
                      }))} />
                      <input className="filter-input" placeholder="Product / item" value={categoryFilterDraft.product || ''} onChange={event => setCategoryFilterDraft(current => ({
                        ...current,
                        product: event.target.value || undefined,
                      }))} />
                      <select
                        aria-label="Analytics OCR status filter"
                        value={categoryFilterDraft.status_filter || ''}
                        onChange={event => setCategoryFilterDraft(current => ({
                          ...current,
                          status_filter: event.target.value || undefined,
                        }))}
                      >
                        <option value="">All statuses</option>
                        <option value="uploaded">Pending OCR</option>
                        <option value="processed">Processed</option>
                        <option value="failed">Failed</option>
                      </select>
                      <button className="primary-button" onClick={() => setCategoryFiltersApplied({ ...categoryFilterDraft })}>Apply filters</button>
                      <button className="secondary-button" onClick={() => {
                        setCategoryFilterDraft({})
                        setCategoryFiltersApplied({})
                      }}>Clear filters</button>
                    </div>
                  )}
                  <div className="category-analytics-list">
                    {categoryAnalytics.map(category => {
                      return (
                        <article className="category-analytics-row" key={category.category_id ?? 'uncategorized'}>
                          <span className="category-swatch" style={{ backgroundColor: category.color }} />
                          <div className="category-analytics-info">
                            <strong>{category.category_name}</strong>
                            <span>{category.confirmed_receipt_count} confirmed · {category.incomplete_receipt_count} incomplete</span>
                            <div className="category-meter"><span style={{ width: `${Math.max(3, Number(category.total_amount) / maxCategoryAmount * 100)}%`, backgroundColor: category.color }} /></div>
                            <small>
                              Average {formatCurrency(Number(category.average_amount))} ·
                              High {formatCurrency(Number(category.highest_amount))} ·
                              Low {formatCurrency(Number(category.lowest_amount))}
                            </small>
                            <small>
                              This week {formatCurrency(Number(category.spending_by_week.at(-1)?.total_amount || 0))} ·
                              This month {formatCurrency(Number(category.spending_by_month.at(-1)?.total_amount || 0))}
                            </small>
                            {category.spending_over_time.length > 0 && (
                              <div className="category-trend">
                                {category.spending_over_time.slice(-7).map(day => {
                                  const peak = Math.max(1, ...category.spending_over_time.map(item => Number(item.total_amount)))
                                  return (
                                    <span
                                      key={day.date}
                                      title={`${day.date}: ${formatCurrency(Number(day.total_amount))}`}
                                      style={{ height: `${Math.max(4, Number(day.total_amount) / peak * 30)}px`, backgroundColor: category.color }}
                                    />
                                  )
                                })}
                              </div>
                            )}
                            {category.spending_by_month.length > 0 && (
                              <div className="category-period-trend" aria-label="Monthly category spending">
                                {category.spending_by_month.slice(-6).map(month => {
                                  const peak = Math.max(1, ...category.spending_by_month.map(item => Number(item.total_amount)))
                                  return (
                                    <span key={month.month}>
                                      <i
                                        title={`${month.month}: ${formatCurrency(Number(month.total_amount))}`}
                                        style={{ height: `${Math.max(3, Number(month.total_amount) / peak * 24)}px`, backgroundColor: category.color }}
                                      />
                                      <small>{month.month.slice(5)}</small>
                                    </span>
                                  )
                                })}
                              </div>
                            )}
                            {category.recent_receipts.length > 0 && (
                              <div className="category-recent-receipts">
                                {category.recent_receipts.map(receipt => (
                                  <button
                                    className="text-button"
                                    key={receipt.receipt_id}
                                    onClick={() => openReceiptReview(receipt.receipt_id)}
                                    title={receipt.filename}
                                  >
                                    {receipt.filename}
                                    {receipt.amount !== null ? ` · ${formatCurrency(Number(receipt.amount))}` : ' · amount pending'}
                                  </button>
                                ))}
                              </div>
                            )}
                          </div>
                          <strong>{formatCurrency(Number(category.total_amount))}</strong>
                          {category.category_id !== null && (
                            <div className="category-report-actions">
                              <button className="text-button" disabled={actionLoading !== ''} onClick={() => void handleExportCategory(category.category_id!, 'pdf')}>PDF</button>
                              <button className="text-button" disabled={actionLoading !== ''} onClick={() => void handleExportCategory(category.category_id!, 'excel')}>Excel</button>
                            </div>
                          )}
                        </article>
                      )
                    })}
                    {categoryAnalytics.length === 0 && <div className="empty-state">No receipts match this date range.</div>}
                  </div>
                </section>
              )}

              {activePage === 'Analytics' && (
                <section className="analytics-grid">
                  <div className="panel collection-panel">
                    <div className="section-heading"><div><h2>Daily collections</h2><p>Totals by transaction date</p></div></div>
                    {dailyCollections.slice(-7).reverse().map(item => (
                      <div className="collection-row" key={item.date}>
                        <span>{item.date}</span><strong>{formatCurrency(Number(item.total_amount))}</strong>
                        <small>{item.transaction_count} transactions</small>
                      </div>
                    ))}
                    {dailyCollections.length === 0 && <div className="empty-state">No daily data for this date range.</div>}
                  </div>
                  <div className="panel collection-panel">
                    <div className="section-heading"><div><h2>Monthly collections</h2><p>Totals by calendar month</p></div></div>
                    {monthlyCollections.slice(-6).reverse().map(item => (
                      <div className="collection-row" key={item.month}>
                        <span>{item.month}</span><strong>{formatCurrency(Number(item.total_amount))}</strong>
                        <small>{item.transaction_count} transactions</small>
                      </div>
                    ))}
                    {monthlyCollections.length === 0 && <div className="empty-state">No monthly data for this date range.</div>}
                  </div>
                </section>
              )}

              <section className="panel receipts-panel">
                <div className="section-heading">
                  <div>
                    <h2>{isReceiptPage ? 'Uploaded Receipts' : activePage === 'Analytics' ? 'Payment Records' : 'Recent Transactions'}</h2>
                    <p>{isReceiptPage ? 'Scan, download, or remove your uploaded receipt files.' : 'Search, filter, edit, and manage your transactions.'}</p>
                  </div>
                  <div className="section-actions">
                    {!isReceiptPage && <button className="secondary-button" onClick={() => openTransactionForm()}>＋ Add transaction</button>}
                    {!isReceiptPage && <button className="text-button" onClick={() => setActivePage('All Receipts')}>View receipts →</button>}
                  </div>
                </div>

                <div className="table-controls">
                  <div className="search-box">
                    <span>⌕</span>
                    <input
                      placeholder={isReceiptPage ? 'Search receipt files…' : 'Search payer name…'}
                      value={payerSearch}
                      onChange={event => {
                        setPayerSearch(event.target.value)
                        setPage(1)
                      }}
                    />
                  </div>
                  {!isReceiptPage && (
                    <>
                      <input className="filter-input" placeholder="Transaction ID" value={transactionIdSearch} onChange={event => {
                        setTransactionIdSearch(event.target.value)
                        setPage(1)
                      }} />
                      <input className="filter-input" type="date" aria-label="From date" value={dateFrom} onChange={event => {
                        setDateFrom(event.target.value)
                        setPage(1)
                      }} />
                      <input className="filter-input" type="date" aria-label="To date" value={dateTo} onChange={event => {
                        setDateTo(event.target.value)
                        setPage(1)
                      }} />
                      <input className="filter-input amount-filter" type="number" min="0" step="0.01" placeholder="Min amount" value={amountMin} onChange={event => {
                        setAmountMin(event.target.value)
                        setPage(1)
                      }} />
                      <input className="filter-input amount-filter" type="number" min="0" step="0.01" placeholder="Max amount" value={amountMax} onChange={event => {
                        setAmountMax(event.target.value)
                        setPage(1)
                      }} />
                      <select value={paymentMethodFilter} onChange={event => {
                        setPaymentMethodFilter(event.target.value)
                        setPage(1)
                      }}>
                        <option value="">All payment methods</option>
                        {paymentMethods.map(method => <option key={method.payment_method} value={method.payment_method}>{method.payment_method}</option>)}
                      </select>
                      <input className="filter-input amount-filter" type="number" min="0" step="0.01" placeholder="Payer threshold" value={threshold} onChange={event => setThreshold(event.target.value)} />
                    </>
                  )}
                  {isReceiptPage && (
                    <>
                      <select
                        aria-label="Filter by category"
                        value={receiptFilters.uncategorized ? 'uncategorized' : receiptFilters.category_id ?? ''}
                        onChange={event => setReceiptFilters(current => ({
                          ...current,
                          category_id: event.target.value && event.target.value !== 'uncategorized' ? Number(event.target.value) : undefined,
                          uncategorized: event.target.value === 'uncategorized' || undefined,
                        }))}
                      >
                        <option value="">All categories</option>
                        <option value="uncategorized">Uncategorized</option>
                        {categories.map(category => <option key={category.id} value={category.id}>{category.name}</option>)}
                      </select>
                      <input className="filter-input" type="date" aria-label="Receipt date from" value={receiptFilters.date_from?.slice(0, 10) || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        date_from: dateBoundary(event.target.value),
                      }))} />
                      <input className="filter-input" type="date" aria-label="Receipt date to" value={receiptFilters.date_to?.slice(0, 10) || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        date_to: dateBoundary(event.target.value, true),
                      }))} />
                      <input className="filter-input amount-filter" type="number" min="0" step="0.01" placeholder="Min amount" value={receiptFilters.amount_min || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        amount_min: event.target.value || undefined,
                      }))} />
                      <input className="filter-input amount-filter" type="number" min="0" step="0.01" placeholder="Max amount" value={receiptFilters.amount_max || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        amount_max: event.target.value || undefined,
                      }))} />
                      <input className="filter-input" placeholder="Merchant" value={receiptFilters.merchant || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        merchant: event.target.value || undefined,
                      }))} />
                      <input className="filter-input" placeholder="Product / item" value={receiptFilters.product || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        product: event.target.value || undefined,
                      }))} />
                      <select
                        aria-label="Filter by OCR status"
                        value={receiptFilters.status_filter || ''}
                        onChange={event => setReceiptFilters(current => ({
                          ...current,
                          status_filter: event.target.value || undefined,
                        }))}
                      >
                        <option value="">All OCR statuses</option>
                        <option value="uploaded">Pending OCR</option>
                        <option value="processed">Processed</option>
                        <option value="failed">Failed</option>
                      </select>
                      <input className="filter-input amount-filter" type="number" min="1" max="12" placeholder="Month" value={receiptFilters.month || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        month: event.target.value ? Number(event.target.value) : undefined,
                      }))} />
                      <input className="filter-input amount-filter" type="number" min="2000" max="2100" placeholder="Year" value={receiptFilters.year || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        year: event.target.value ? Number(event.target.value) : undefined,
                      }))} />
                      <button className="primary-button" onClick={() => void applyReceiptFilters()}>Apply filters</button>
                      <button className="secondary-button" onClick={() => {
                        clearReceiptFilters()
                        setPage(1)
                      }}>Clear filters</button>
                      <label className="export-raw-toggle">
                        <input type="checkbox" checked={includeRawPdfText} onChange={event => setIncludeRawPdfText(event.target.checked)} />
                        Include OCR text
                      </label>
                      <button
                        className="secondary-button"
                        onClick={handleExportReceiptExcels}
                        disabled={selectedReceiptIds.length === 0 || actionLoading !== ''}
                      >
                        {actionLoading === 'export-receipts-excel' ? 'Generating Excel…' : `Export ${selectedReceiptIds.length || ''} selected Excel`}
                      </button>
                      {receiptSearchResults !== null && (
                        <>
                          <button
                            className="secondary-button"
                            onClick={() => void handleExportFilteredReceipts('excel')}
                            disabled={filteredReceipts.length === 0 || actionLoading !== ''}
                          >
                            Export filtered Excel
                          </button>
                          <button
                            className="secondary-button"
                            onClick={() => void handleExportFilteredReceipts('pdf')}
                            disabled={filteredReceipts.length === 0 || actionLoading !== ''}
                          >
                            Export filtered PDF
                          </button>
                        </>
                      )}
                      <button
                        className="primary-button"
                        onClick={handleExportReceiptPdfs}
                        disabled={selectedReceiptIds.length === 0 || actionLoading !== ''}
                      >
                        {actionLoading === 'export-receipts-pdf' ? 'Generating PDF…' : `Export ${selectedReceiptIds.length || ''} selected PDF`}
                      </button>
                    </>
                  )}
                </div>

                <div className="table-wrapper">
                  <table>
                    <thead>
                      <tr>
                        {isReceiptPage && (
                          <th>
                            <input
                              type="checkbox"
                              aria-label="Select all visible receipts for PDF export"
                              checked={filteredReceipts.length > 0 && filteredReceipts.every(receipt => selectedReceiptIds.includes(receipt.id))}
                              onChange={event => updateVisibleReceiptSelection(event.target.checked)}
                            />
                          </th>
                        )}
                        <th>{isReceiptPage ? 'RECEIPT NAME' : 'PAYER NAME'}</th>
                        <th>{isReceiptPage ? 'FILE' : 'TRANSACTION ID'}</th>
                        <th>{isReceiptPage ? 'UPLOADED' : 'DATE'}</th>
                        <th>AMOUNT</th>
                        <th>STATUS</th>
                        <th>{isReceiptPage ? 'OCR' : 'PAYMENT'}</th>
                        {isReceiptPage && <th>CATEGORY</th>}
                        {!isReceiptPage && <th>REFERENCE</th>}
                        <th>ACTIONS</th>
                      </tr>
                    </thead>
                    <tbody>
                      {isReceiptPage ? filteredReceipts.map(receipt => {
                        const processed = receipt.processing_status === 'processed'
                        const busy = actionLoading === `delete-receipt-${receipt.id}` || actionLoading === `download-${receipt.id}`
                        return (
                          <tr key={`receipt-${receipt.id}`}>
                            <td>
                              <input
                                type="checkbox"
                                aria-label={`Select ${receipt.original_filename} for PDF export`}
                                checked={selectedReceiptIds.includes(receipt.id)}
                                onChange={event => updateReceiptSelection(receipt.id, event.target.checked)}
                              />
                            </td>
                            <td><div className="receipt-name"><span className="receipt-icon">▤</span><strong>{receipt.original_filename}</strong></div></td>
                            <td>Receipt file</td>
                            <td>{new Date(receipt.upload_date).toLocaleDateString('en-IN')}</td>
                            <td className="amount-cell">—</td>
                            <td><span className={`status-badge ${processed ? 'verified' : 'pending'}`}><span />{receipt.processing_status}</span></td>
                            <td>{processed ? 'Available' : 'Not scanned'}</td>
                            <td>
                              <select
                                aria-label={`Category for ${receipt.original_filename}`}
                                value={receipt.category_id ?? ''}
                                disabled={actionLoading === `category-${receipt.id}`}
                                onChange={event => void changeReceiptCategory(receipt.id, event.target.value)}
                              >
                                <option value="">Uncategorized</option>
                                {categories.map(category => <option key={category.id} value={category.id}>{category.name}</option>)}
                              </select>
                            </td>
                            <td className="row-actions">
                              <button className="text-button" disabled={busy} onClick={() => openReceiptReview(receipt.id)}>Review / OCR</button>
                              <button className="text-button" disabled={busy} onClick={() => openTransactionForm(receipt.id)}>Add payment</button>
                              <button className="text-button" disabled={busy} onClick={() => handleDownloadReceipt(receipt)}>Download</button>
                              <button className="text-button danger-text" disabled={busy} onClick={() => handleDeleteReceipt(receipt)}>Delete</button>
                            </td>
                          </tr>
                        )
                      }) : transactions.map(transaction => {
                        const busy = actionLoading === `delete-transaction-${transaction.id}`
                        return (
                          <tr key={`transaction-${transaction.id}`}>
                            <td><div className="receipt-name"><span className="receipt-icon">₹</span><strong>{transaction.payer_name || 'Unknown payer'}</strong></div></td>
                            <td>{transaction.transaction_id || '—'}</td>
                            <td>{new Date(transaction.transaction_date).toLocaleDateString('en-IN')}</td>
                            <td className="amount-cell">{formatCurrency(Number(transaction.amount))}</td>
                            <td><span className={`status-badge ${transaction.duplicate_status ? 'pending' : 'verified'}`}><span />{transaction.duplicate_status ? 'Possible duplicate' : 'Recorded'}</span></td>
                            <td>{transaction.payment_method || '—'}</td>
                            <td>{transaction.reference_number || '—'}</td>
                            <td className="row-actions">
                              <button className="text-button" onClick={() => handleEditTransaction(transaction)}>Edit</button>
                              <button className="text-button danger-text" disabled={busy} onClick={() => handleDeleteTransaction(transaction)}>Delete</button>
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                  {isReceiptPage && filteredReceipts.length === 0 && <div className="empty-state">No uploaded receipts found.</div>}
                  {!isReceiptPage && transactions.length === 0 && <div className="empty-state">No matching transactions found.</div>}
                </div>
                <div className="table-footer">
                  {isReceiptPage
                    ? `Showing ${filteredReceipts.length} of ${receipts.length} receipts`
                    : (
                      <div className="pagination">
                        <span>Page {page} · {transactions.length} transaction{transactions.length === 1 ? '' : 's'}</span>
                        <div>
                          <button className="secondary-button" disabled={page <= 1 || dataLoading} onClick={() => setPage(current => current - 1)}>Previous</button>
                          <button className="secondary-button" disabled={transactions.length < 20 || dataLoading} onClick={() => setPage(current => current + 1)}>Next</button>
                        </div>
                      </div>
                    )}
                </div>
              </section>
            </>
          )}
          <footer className="footer">© 2026 ReceiptIQ. Smart Receipt Scanning &amp; Payment Analysis.</footer>
        </div>
      </main>
    </div>
  )
}

export default App
