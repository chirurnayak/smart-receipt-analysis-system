import { useEffect, useMemo, useState, type FormEvent } from 'react'
import {
  ArrowDown,
  ArrowRight,
  ArrowUp,
  ArrowUpDown,
  CheckCircle2,
  ChevronRight,
  Download,
  Edit3,
  FileSpreadsheet,
  FileText,
  Filter,
  HelpCircle,
  IndianRupee,
  LayoutDashboard,
  LogOut,
  Menu,
  Plus,
  PlusCircle,
  ScanLine,
  ScanSearch,
  Search,
  Tags,
  Trash2,
  UploadCloud,
  X,
} from 'lucide-react'
import AuthPanel from './components/AuthPanel'
import BulkUploadPanel from './components/BulkUploadPanel'
import CategoriesPanel from './components/CategoriesPanel'
import DashboardOverview from './components/DashboardOverview'
import ReceiptHierarchyView from './components/ReceiptHierarchyView'
import ReceiptReview from './components/ReceiptReview'
import TransactionEditor from './components/TransactionEditor'
import {
  ACCESS_TOKEN_KEY,
  AUTH_EXPIRED_EVENT,
  hasValidStoredToken,
} from './services/api'
import {
  assignReceiptCategory,
  createTransaction,
  deleteReceipt,
  deleteTransaction,
  downloadGroupedTemplePdf,
  downloadReceipt,
  downloadReceiptExcels,
  downloadReceiptPdfs,
  getCurrentUser,
  getErrorMessage,
  getReceiptFilterSummary,
  listCategories,
  listReceipts,
  listTransactions,
  updateGeminiOcrPreference,
  updateTransaction,
  type Receipt,
  type ReceiptCategory,
  type ReceiptFilterSummary,
  type ReceiptFilters,
  type Transaction,
  type TransactionFilters,
  type TransactionPayload,
  type User,
} from './services/backend'
import './App.css'

type NavPage =
  | 'Dashboard'
  | 'Upload Receipt'
  | 'All Receipts'
  | 'Categories'
  | 'OCR Review'

interface ToastItem {
  id: number
  message: string
  tone: 'success' | 'error'
}

const VALID_PAGES: NavPage[] = [
  'Dashboard',
  'Upload Receipt',
  'All Receipts',
  'Categories',
  'OCR Review',
]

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
  const [receiptFilterSummary, setReceiptFilterSummary] = useState<ReceiptFilterSummary | null>(null)
  const [dashboardReceiptSummary, setDashboardReceiptSummary] = useState<ReceiptFilterSummary | null>(null)
  const [receiptFiltersApplied, setReceiptFiltersApplied] = useState<ReceiptFilters>({})
  const [categories, setCategories] = useState<ReceiptCategory[]>([])
  const [transactions, setTransactions] = useState<Transaction[]>([])
  const [allTransactions, setAllTransactions] = useState<Transaction[]>([])
  const [activePage, setActivePage] = useState<NavPage>(() => {
    const savedPage = sessionStorage.getItem('receiptiq_active_page') as NavPage | null
    if (savedPage && VALID_PAGES.includes(savedPage)) {
      return savedPage
    }
    return 'Dashboard'
  })
  const [mobileNavOpen, setMobileNavOpen] = useState(false)
  const [showFiltersDrawer, setShowFiltersDrawer] = useState(false)
  const [payerSearch, setPayerSearch] = useState('')
  const [page, setPage] = useState(1)
  const [receiptFilters, setReceiptFilters] = useState<ReceiptFilters>({})
  const [receiptSort, setReceiptSort] = useState<{ key: 'name' | 'date' | 'status' | 'category'; dir: 'asc' | 'desc' }>({
    key: 'date',
    dir: 'desc',
  })
  const [txSort, setTxSort] = useState<{ key: 'payer' | 'date' | 'amount'; dir: 'asc' | 'desc' }>({
    key: 'date',
    dir: 'desc',
  })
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
  const [receiptViewMode, setReceiptViewMode] = useState<'hierarchy' | 'flat'>('hierarchy')
  const [toasts, setToasts] = useState<ToastItem[]>([])

  function pushToast(message: string, tone: 'success' | 'error' = 'success') {
    const id = Date.now() + Math.floor(Math.random() * 1000)
    setToasts(current => [...current, { id, message, tone }])
    window.setTimeout(() => {
      setToasts(current => current.filter(t => t.id !== id))
    }, 3800)
  }

  function toggleReceiptSelection(receiptId: number, checked: boolean) {
    setSelectedReceiptIds(current => {
      if (checked) return current.includes(receiptId) ? current : [...current, receiptId]
      return current.filter(id => id !== receiptId)
    })
  }

  function toggleReceiptSelectionMany(ids: number[], checked: boolean) {
    setSelectedReceiptIds(current => {
      if (checked) {
        const merged = new Set([...current, ...ids])
        return Array.from(merged)
      }
      const removeSet = new Set(ids)
      return current.filter(id => !removeSet.has(id))
    })
  }

  async function handleExportEntityPdf(receiptIds: number[], entityName: string) {
    if (receiptIds.length === 0) return
    setActionLoading('export-receipts-pdf')
    setError('')
    try {
      await downloadReceiptPdfs(receiptIds, includeRawPdfText, {})
      pushToast(`Exported PDF for "${entityName}".`)
    } catch (requestError) {
      setError(getErrorMessage(requestError, `Could not export PDF for ${entityName}.`))
    } finally {
      setActionLoading('')
    }
  }

  async function handleExportCategoryPdf(categoryId: number | null, categoryName: string, receiptIds: number[]) {
    if (receiptIds.length === 0) return
    setActionLoading('export-receipts-pdf')
    setError('')
    try {
      if (categoryId !== null) {
        await downloadReceiptPdfs([], includeRawPdfText, { category_id: categoryId })
      } else {
        await downloadReceiptPdfs(receiptIds, includeRawPdfText, {})
      }
      pushToast(`Exported PDF for category "${categoryName}".`)
    } catch (requestError) {
      setError(getErrorMessage(requestError, `Could not export PDF for ${categoryName}.`))
    } finally {
      setActionLoading('')
    }
  }

  useEffect(() => {
    function handleAuthExpired() {
      localStorage.removeItem(ACCESS_TOKEN_KEY)
      setUser(null)
      setReceipts([])
      setReceiptSearchResults(null)
      setCategories([])
      setTransactions([])
      setAllTransactions([])
      setDashboardReceiptSummary(null)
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
    page,
    page_size: 20,
  }), [payerSearch, page])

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
    const timeout = window.setTimeout(() => {
      setDataLoading(true)
      Promise.all([
        listReceipts(),
        listCategories(),
        listTransactions({ page: 1, page_size: 100 }),
        getReceiptFilterSummary({}).catch(() => null),
      ])
        .then(([receiptData, categoryData, allTxData, summaryData]) => {
          if (!active) return
          setReceipts(receiptData)
          setCategories(categoryData)
          setAllTransactions(allTxData)
          setDashboardReceiptSummary(summaryData)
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
  }, [user, refreshVersion])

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

  const pendingReceipts = receipts.filter(receipt => receipt.processing_status !== 'processed').length
  const isReceiptPage = activePage === 'All Receipts'

  const filteredReceipts = useMemo(() => {
    const base = (receiptSearchResults || receipts).filter(receipt =>
      receipt.original_filename.toLowerCase().includes(payerSearch.toLowerCase()),
    )
    const dir = receiptSort.dir === 'asc' ? 1 : -1
    return [...base].sort((a, b) => {
      if (receiptSort.key === 'name') {
        return a.original_filename.localeCompare(b.original_filename) * dir
      }
      if (receiptSort.key === 'status') {
        return a.processing_status.localeCompare(b.processing_status) * dir
      }
      if (receiptSort.key === 'category') {
        return (a.category_name || 'Uncategorized').localeCompare(b.category_name || 'Uncategorized') * dir
      }
      return (new Date(a.upload_date).getTime() - new Date(b.upload_date).getTime()) * dir
    })
  }, [receipts, receiptSearchResults, payerSearch, receiptSort])

  const sortedTransactions = useMemo(() => {
    const dir = txSort.dir === 'asc' ? 1 : -1
    return [...transactions].sort((a, b) => {
      if (txSort.key === 'payer') {
        return (a.payer_name || '').localeCompare(b.payer_name || '') * dir
      }
      if (txSort.key === 'amount') {
        return ((Number(a.amount) || 0) - (Number(b.amount) || 0)) * dir
      }
      return (new Date(a.transaction_date).getTime() - new Date(b.transaction_date).getTime()) * dir
    })
  }, [transactions, txSort])

  const activeFilterCount = useMemo(
    () => Object.values(receiptFilters).filter(v => v !== undefined && v !== '').length,
    [receiptFilters],
  )

  const workspaceNavigation: Array<{ name: NavPage; icon: typeof LayoutDashboard; badge?: number }> = [
    { name: 'Dashboard', icon: LayoutDashboard },
    { name: 'Upload Receipt', icon: UploadCloud },
    { name: 'All Receipts', icon: FileText },
    { name: 'Categories', icon: Tags },
    { name: 'OCR Review', icon: ScanSearch, badge: pendingReceipts > 0 ? pendingReceipts : undefined },
  ]

  function navigateTo(nextPage: NavPage) {
    setActivePage(nextPage)
    setMobileNavOpen(false)
    setError('')
  }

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
    setMobileNavOpen(false)
    closeTransactionForm()
  }

  async function changeGeminiOcrPreference(enabled: boolean) {
    setActionLoading('gemini-preference')
    setError('')
    try {
      setUser(await updateGeminiOcrPreference(enabled))
      pushToast(`Cloud Gemini OCR ${enabled ? 'enabled' : 'disabled'}.`)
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
      const [filtered, summaryData] = await Promise.all([
        listReceipts(receiptFilters),
        getReceiptFilterSummary(receiptFilters),
      ])
      setReceiptSearchResults(filtered)
      setReceiptFilterSummary(summaryData)
      setReceiptFiltersApplied({ ...receiptFilters })
      pushToast(`Found ${filtered.length} matching receipt${filtered.length === 1 ? '' : 's'}.`)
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
    setReceiptFilterSummary(null)
  }

  async function changeReceiptCategory(receiptId: number, value: string) {
    setActionLoading(`category-${receiptId}`)
    setError('')
    try {
      await assignReceiptCategory(receiptId, value ? Number(value) : null)
      setRefreshVersion(current => current + 1)
      if (receiptSearchResults !== null) await applyReceiptFilters()
      pushToast('Receipt category updated.')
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
        pushToast('Transaction updated.')
      } else {
        await createTransaction(payload)
        pushToast('Transaction added.')
      }
      closeTransactionForm()
      setPage(1)
      setRefreshVersion(value => value + 1)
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
      pushToast('Transaction deleted.')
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
      pushToast(`Deleted ${receipt.original_filename}.`)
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

  async function handleExportReceiptPdfs() {
    if (selectedReceiptIds.length === 0) {
      setError('Select at least one receipt before exporting to PDF.')
      return
    }
    if (actionLoading !== '') return
    setActionLoading('export-receipts-pdf')
    setError('')
    try {
      await downloadReceiptPdfs(selectedReceiptIds, includeRawPdfText)
      pushToast('PDF export generated.')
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
      pushToast(`Filtered ${format.toUpperCase()} export generated.`)
    } catch (exportError) {
      setError(getErrorMessage(exportError, `Could not export the filtered receipts as ${format.toUpperCase()}.`))
    } finally {
      setActionLoading('')
    }
  }

  async function handleExportGroupedTemplePdf() {
    const targetIds = selectedReceiptIds.length > 0
      ? selectedReceiptIds
      : filteredReceipts.map(receipt => receipt.id)
    if (targetIds.length === 0) return
    setActionLoading('export-temple-pdf')
    setError('')
    try {
      await downloadGroupedTemplePdf(targetIds, receiptFiltersApplied)
      pushToast('Grouped Temple PDF report generated.')
    } catch (exportError) {
      setError(getErrorMessage(exportError, 'Could not generate grouped Temple PDF report.'))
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
      pushToast('Excel export generated.')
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
    setTransactions([])
    setAllTransactions([])
    setDashboardReceiptSummary(null)
    setSelectedReceiptForReview(null)
    setSelectedReceiptIds([])
    setError('')
    closeTransactionForm()
  }

  function handleAuthenticated(authenticatedUser: User) {
    setError('')
    setUser(authenticatedUser)
  }

  function toggleReceiptSort(key: 'name' | 'date' | 'status' | 'category') {
    setReceiptSort(cur => cur.key === key ? { key, dir: cur.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: 'asc' })
  }

  function toggleTxSort(key: 'payer' | 'date' | 'amount') {
    setTxSort(cur => cur.key === key ? { key, dir: cur.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: 'asc' })
  }

  function renderSortIcon(active: boolean, dir: 'asc' | 'desc') {
    if (!active) return <ArrowUpDown size={12} style={{ opacity: 0.45 }} />
    return dir === 'asc' ? <ArrowUp size={12} /> : <ArrowDown size={12} />
  }

  if (authChecking) {
    return (
      <main className="auth-screen">
        <div className="auth-card" style={{ textAlign: 'center' }}>
          <div className="brand-icon" style={{ margin: '0 auto 16px' }}>
            <ScanLine size={20} />
          </div>
          <p style={{ margin: 0, color: '#6E5A3E', fontSize: '13px' }}>Verifying your ReceiptIQ session…</p>
        </div>
      </main>
    )
  }

  if (!user) {
    return (
      <>
        {error && <div className="app-alert" role="alert" style={{ margin: '16px auto', maxWidth: '440px' }}>{error}</div>}
        <AuthPanel onAuthenticated={handleAuthenticated} />
      </>
    )
  }

  const pageMeta: Record<NavPage, { eyebrow: string; title: string; subtitle: string }> = {
    Dashboard: {
      eyebrow: 'OVERVIEW',
      title: `Good day, ${user.name}`,
      subtitle: 'Monitor OCR extraction throughput, payment trends, and recent financial activity.',
    },
    'Upload Receipt': {
      eyebrow: 'INGESTION',
      title: 'Upload Receipt',
      subtitle: 'Batch upload receipt images or PDFs and extract structured transaction data.',
    },
    'All Receipts': {
      eyebrow: 'RECORDS',
      title: 'All Receipts',
      subtitle: 'Search, filter by metadata, assign categories, and export consolidated reports.',
    },
    Categories: {
      eyebrow: 'TAXONOMY',
      title: 'Categories',
      subtitle: 'Organize receipt categories and tailor custom OCR extraction fields.',
    },
    'OCR Review': {
      eyebrow: 'VERIFICATION',
      title: 'OCR Review',
      subtitle: 'Inspect original documents side-by-side with extracted fields and confidence scores.',
    },
  }

  const activeMeta = pageMeta[activePage]

  return (
    <div className="app-layout">
      <div
        className={`sidebar-backdrop ${mobileNavOpen ? 'open' : ''}`}
        onClick={() => setMobileNavOpen(false)}
        aria-hidden="true"
      />

      <aside className={`sidebar ${mobileNavOpen ? 'open' : ''}`}>
        <div className="sidebar-header-row">
          <div className="brand">
            <div className="brand-icon">
              <ScanLine size={20} strokeWidth={2.4} />
            </div>
            <div>
              <h2>ReceiptIQ</h2>
              <span>SMART RECEIPT OCR</span>
            </div>
          </div>
          <button
            type="button"
            className="sidebar-close-btn"
            onClick={() => setMobileNavOpen(false)}
            aria-label="Close navigation"
          >
            <X size={16} />
          </button>
        </div>

        <div className="nav-section">
          <div className="nav-label">Workspace</div>
          <nav className="navigation" aria-label="Workspace navigation">
            {workspaceNavigation.map(item => {
              const Icon = item.icon
              return (
                <button
                  key={item.name}
                  type="button"
                  className={`nav-item ${activePage === item.name ? 'active' : ''}`}
                  onClick={() => navigateTo(item.name)}
                >
                  <span className="nav-icon-wrap">
                    <Icon size={16} />
                  </span>
                  <span>{item.name}</span>
                  {item.badge !== undefined && <span className="nav-badge tabular-nums">{item.badge}</span>}
                </button>
              )
            })}
          </nav>
        </div>

        <div className="sidebar-bottom">
          <div className="help-card">
            <div className="help-card-top">
              <div className="help-icon">
                <HelpCircle size={16} />
              </div>
              <h3>Need assistance?</h3>
            </div>
            <p>Manage receipt extraction templates, categories, and financial exports seamlessly.</p>
            <button
              type="button"
              onClick={() => setError('For account assistance, contact your system administrator.')}
            >
              Get Help <ArrowRight size={12} />
            </button>
          </div>

          <div className="profile">
            <div className="avatar">{user.name.charAt(0).toUpperCase()}</div>
            <div className="profile-info">
              <strong>{user.name}</strong>
              <span>{user.email}</span>
            </div>
            <button className="profile-menu" type="button" onClick={signOut} title="Sign out" aria-label="Sign out">
              <LogOut size={15} />
            </button>
          </div>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="mobile-menu-btn"
              onClick={() => setMobileNavOpen(true)}
              aria-label="Open navigation menu"
            >
              <Menu size={18} />
            </button>
            <div className="breadcrumb">
              <span>Workspace</span>
              <ChevronRight size={13} color="#8C7350" />
              <strong>{activePage}</strong>
            </div>
          </div>

          <div className="topbar-right">
            <span className="date-label tabular-nums">
              {new Date().toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })}
            </span>
            <div className="avatar small-avatar" title={user.name}>{user.name.charAt(0).toUpperCase()}</div>
          </div>
        </header>

        <div className="page-content">
          <section className="welcome-section">
            <div>
              <p className="eyebrow">{activeMeta.eyebrow}</p>
              <h1>{activeMeta.title}</h1>
              <p className="subtitle">{activeMeta.subtitle}</p>
            </div>
            <div className="welcome-actions">
              {activePage === 'Dashboard' && (
                <button
                  type="button"
                  className="secondary-button"
                  onClick={() => openTransactionForm()}
                >
                  <Plus size={15} /> Add Transaction
                </button>
              )}
              <button
                type="button"
                className="primary-button"
                onClick={() => {
                  navigateTo('Upload Receipt')
                  closeTransactionForm()
                }}
              >
                <UploadCloud size={15} /> Upload Receipt
              </button>
            </div>
          </section>

          {error && !draft && (
            <div className="app-alert" role="alert">
              <span>{error}</span>
              <button type="button" className="text-button" onClick={() => setError('')} aria-label="Dismiss alert">
                <X size={14} />
              </button>
            </div>
          )}

          {dataLoading && <div className="loading-message" role="status">Syncing your financial records…</div>}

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
              receipts={receipts}
              onChanged={() => setRefreshVersion(value => value + 1)}
              onReviewReceipt={openReceiptReview}
              onDownloadReceipt={receipt => void downloadReceipt(receipt)}
              onDeleteReceipt={handleDeleteReceipt}
            />
          ) : (
            <div className="page-enter" style={{ display: 'grid', gap: '20px' }}>
              {activePage === 'Dashboard' && (
                <DashboardOverview
                  receipts={receipts}
                  categories={categories}
                  transactions={allTransactions}
                  receiptSummary={dashboardReceiptSummary}
                  loading={dataLoading}
                  onNavigate={next => navigateTo(next as NavPage)}
                />
              )}

              <section className="panel receipts-panel">
                <div className="section-heading">
                  <div>
                    <h2>{isReceiptPage ? 'Uploaded Receipts' : 'Recent Transactions'}</h2>
                    <p>
                      {isReceiptPage
                        ? 'Scan, categorize, filter, download, or export your uploaded receipt files.'
                        : 'Search, sort, edit, and manage your recorded payment transactions.'}
                    </p>
                  </div>
                  <div className="section-actions">
                    {!isReceiptPage && (
                      <>
                        <button className="secondary-button" type="button" onClick={() => openTransactionForm()}>
                          <Plus size={14} /> Add transaction
                        </button>
                        <button className="text-button" type="button" onClick={() => navigateTo('All Receipts')}>
                          View all receipts <ArrowRight size={13} />
                        </button>
                      </>
                    )}
                    {isReceiptPage && (
                      <div className="row-actions">
                        <button
                          type="button"
                          className={receiptViewMode === 'hierarchy' ? 'primary-button' : 'secondary-button'}
                          style={{ padding: '6px 11px', fontSize: '12px' }}
                          onClick={() => setReceiptViewMode('hierarchy')}
                        >
                          By Category &amp; Entity
                        </button>
                        <button
                          type="button"
                          className={receiptViewMode === 'flat' ? 'primary-button' : 'secondary-button'}
                          style={{ padding: '6px 11px', fontSize: '12px' }}
                          onClick={() => setReceiptViewMode('flat')}
                        >
                          Flat List
                        </button>
                        <button
                          type="button"
                          className="secondary-button"
                          onClick={() => setShowFiltersDrawer(v => !v)}
                        >
                          <Filter size={14} />
                          {showFiltersDrawer ? 'Hide Filters' : 'Filters'}
                          {activeFilterCount > 0 && <span className="nav-badge tabular-nums">{activeFilterCount}</span>}
                        </button>
                      </div>
                    )}
                  </div>
                </div>

                <div className="table-controls">
                  <div className="search-box">
                    <Search size={15} />
                    <input
                      placeholder={isReceiptPage ? 'Search receipt filenames…' : 'Search payer name…'}
                      value={payerSearch}
                      onChange={event => {
                        setPayerSearch(event.target.value)
                        setPage(1)
                      }}
                    />
                    {payerSearch && (
                      <button type="button" className="text-button" onClick={() => setPayerSearch('')} aria-label="Clear search">
                        <X size={13} />
                      </button>
                    )}
                  </div>

                  {isReceiptPage && (
                    <div className="row-actions" style={{ marginLeft: 'auto' }}>
                      <label className="export-raw-toggle">
                        <input type="checkbox" checked={includeRawPdfText} onChange={event => setIncludeRawPdfText(event.target.checked)} />
                        Include OCR text
                      </label>
                      <button
                        className="secondary-button"
                        type="button"
                        onClick={handleExportReceiptExcels}
                        disabled={selectedReceiptIds.length === 0 || actionLoading !== ''}
                      >
                        <FileSpreadsheet size={14} />
                        {actionLoading === 'export-receipts-excel' ? 'Generating…' : `Excel (${selectedReceiptIds.length})`}
                      </button>
                      <button
                        className="primary-button"
                        type="button"
                        onClick={handleExportReceiptPdfs}
                        disabled={actionLoading !== ''}
                      >
                        <FileText size={14} />
                        {actionLoading === 'export-receipts-pdf' ? 'Generating…' : `Export PDF (${selectedReceiptIds.length})`}
                      </button>
                      <button
                        className="secondary-button"
                        type="button"
                        onClick={() => void handleExportGroupedTemplePdf()}
                        disabled={(selectedReceiptIds.length === 0 && filteredReceipts.length === 0) || actionLoading !== ''}
                      >
                        {actionLoading === 'export-temple-pdf' ? 'Generating…' : 'Grouped Temple PDF'}
                      </button>
                    </div>
                  )}
                </div>

                {isReceiptPage && showFiltersDrawer && (
                  <div className="filter-drawer">
                    <label className="filter-field">
                      <span>Category</span>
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
                    </label>
                    <label className="filter-field">
                      <span>OCR Status</span>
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
                    </label>
                    <label className="filter-field">
                      <span>Date From</span>
                      <input className="filter-input" type="date" aria-label="Receipt date from" value={receiptFilters.date_from?.slice(0, 10) || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        date_from: dateBoundary(event.target.value),
                      }))} />
                    </label>
                    <label className="filter-field">
                      <span>Date To</span>
                      <input className="filter-input" type="date" aria-label="Receipt date to" value={receiptFilters.date_to?.slice(0, 10) || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        date_to: dateBoundary(event.target.value, true),
                      }))} />
                    </label>
                    <label className="filter-field">
                      <span>Exact Amount</span>
                      <input className="filter-input" type="number" min="0" step="0.01" placeholder="0.00" value={receiptFilters.amount || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        amount: event.target.value || undefined,
                      }))} />
                    </label>
                    <label className="filter-field">
                      <span>Min Amount</span>
                      <input className="filter-input" type="number" min="0" step="0.01" placeholder="0.00" value={receiptFilters.amount_min || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        amount_min: event.target.value || undefined,
                      }))} />
                    </label>
                    <label className="filter-field">
                      <span>Max Amount</span>
                      <input className="filter-input" type="number" min="0" step="0.01" placeholder="0.00" value={receiptFilters.amount_max || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        amount_max: event.target.value || undefined,
                      }))} />
                    </label>
                    <label className="filter-field">
                      <span>Merchant / Temple</span>
                      <input className="filter-input" placeholder="Merchant / Temple" value={receiptFilters.merchant || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        merchant: event.target.value || undefined,
                      }))} />
                    </label>
                    <label className="filter-field">
                      <span>Donor / Person</span>
                      <input className="filter-input" placeholder="Donor / Person" value={receiptFilters.donor || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        donor: event.target.value || undefined,
                      }))} />
                    </label>
                    <label className="filter-field">
                      <span>Receipt Number</span>
                      <input className="filter-input" placeholder="Receipt number" value={receiptFilters.receipt_number || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        receipt_number: event.target.value || undefined,
                      }))} />
                    </label>
                    <label className="filter-field">
                      <span>Payment Method</span>
                      <input className="filter-input" placeholder="UPI, Cash, Card…" value={receiptFilters.payment_method || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        payment_method: event.target.value || undefined,
                      }))} />
                    </label>
                    <label className="filter-field">
                      <span>Product / Item</span>
                      <input className="filter-input" placeholder="Product / item" value={receiptFilters.product || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        product: event.target.value || undefined,
                      }))} />
                    </label>
                    <label className="filter-field">
                      <span>Month (1–12)</span>
                      <input className="filter-input" type="number" min="1" max="12" placeholder="Month" value={receiptFilters.month || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        month: event.target.value ? Number(event.target.value) : undefined,
                      }))} />
                    </label>
                    <label className="filter-field">
                      <span>Year</span>
                      <input className="filter-input" type="number" min="2000" max="2100" placeholder="Year" value={receiptFilters.year || ''} onChange={event => setReceiptFilters(current => ({
                        ...current,
                        year: event.target.value ? Number(event.target.value) : undefined,
                      }))} />
                    </label>

                    <div className="filter-actions-bar">
                      <div className="row-actions">
                        <button className="primary-button" type="button" onClick={() => void applyReceiptFilters()}>
                          Apply filters
                        </button>
                        <button
                          className="secondary-button"
                          type="button"
                          onClick={() => {
                            clearReceiptFilters()
                            setPage(1)
                          }}
                        >
                          Clear filters
                        </button>
                      </div>
                      {receiptSearchResults !== null && (
                        <div className="row-actions">
                          <button
                            className="secondary-button"
                            type="button"
                            onClick={() => void handleExportFilteredReceipts('excel')}
                            disabled={filteredReceipts.length === 0 || actionLoading !== ''}
                          >
                            Export filtered Excel
                          </button>
                          <button
                            className="secondary-button"
                            type="button"
                            onClick={() => void handleExportFilteredReceipts('pdf')}
                            disabled={filteredReceipts.length === 0 || actionLoading !== ''}
                          >
                            Export filtered PDF
                          </button>
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {isReceiptPage && receiptFilterSummary !== null && (
                  <div className="filter-summary-bar" role="status">
                    <span><strong>{receiptFilterSummary.matching_receipts}</strong> matching receipt(s)</span>
                    <span>Total: <strong>{formatCurrency(Number(receiptFilterSummary.total_amount || 0))}</strong></span>
                    <span>Highest: <strong>{receiptFilterSummary.highest_amount !== null ? formatCurrency(Number(receiptFilterSummary.highest_amount)) : '—'}</strong></span>
                    <span>Lowest: <strong>{receiptFilterSummary.lowest_amount !== null ? formatCurrency(Number(receiptFilterSummary.lowest_amount)) : '—'}</strong></span>
                    <span>Unique donors: <strong>{receiptFilterSummary.unique_donors}</strong></span>
                  </div>
                )}

                {isReceiptPage && receiptViewMode === 'hierarchy' ? (
                  <ReceiptHierarchyView
                    receipts={filteredReceipts}
                    categories={categories}
                    selectedReceiptIds={selectedReceiptIds}
                    actionLoading={actionLoading}
                    onToggleReceipt={toggleReceiptSelection}
                    onToggleMany={toggleReceiptSelectionMany}
                    onReviewReceipt={openReceiptReview}
                    onDownloadReceipt={receipt => void downloadReceipt(receipt)}
                    onDeleteReceipt={handleDeleteReceipt}
                    onExportEntityPdf={handleExportEntityPdf}
                    onExportCategoryPdf={handleExportCategoryPdf}
                    onEntityUpdated={() => setRefreshVersion(value => value + 1)}
                  />
                ) : (
                <div className="table-wrapper">
                  <table>
                    <thead>
                      <tr>
                        {isReceiptPage && (
                          <th style={{ width: '40px' }}>
                            <input
                              type="checkbox"
                              aria-label="Select all visible receipts for PDF export"
                              checked={filteredReceipts.length > 0 && filteredReceipts.every(receipt => selectedReceiptIds.includes(receipt.id))}
                              onChange={event => updateVisibleReceiptSelection(event.target.checked)}
                            />
                          </th>
                        )}
                        <th>
                          <button
                            type="button"
                            className={`sort-header-btn ${(isReceiptPage ? receiptSort.key === 'name' : txSort.key === 'payer') ? 'active' : ''}`}
                            onClick={() => isReceiptPage ? toggleReceiptSort('name') : toggleTxSort('payer')}
                          >
                            {isReceiptPage ? 'RECEIPT NAME' : 'PAYER NAME'}
                            {isReceiptPage
                              ? renderSortIcon(receiptSort.key === 'name', receiptSort.dir)
                              : renderSortIcon(txSort.key === 'payer', txSort.dir)}
                          </button>
                        </th>
                        <th>{isReceiptPage ? 'TYPE' : 'TRANSACTION ID'}</th>
                        <th>
                          <button
                            type="button"
                            className={`sort-header-btn ${(isReceiptPage ? receiptSort.key === 'date' : txSort.key === 'date') ? 'active' : ''}`}
                            onClick={() => isReceiptPage ? toggleReceiptSort('date') : toggleTxSort('date')}
                          >
                            {isReceiptPage ? 'UPLOADED' : 'DATE'}
                            {isReceiptPage
                              ? renderSortIcon(receiptSort.key === 'date', receiptSort.dir)
                              : renderSortIcon(txSort.key === 'date', txSort.dir)}
                          </button>
                        </th>
                        <th>
                          {isReceiptPage ? (
                            'AMOUNT'
                          ) : (
                            <button
                              type="button"
                              className={`sort-header-btn ${txSort.key === 'amount' ? 'active' : ''}`}
                              onClick={() => toggleTxSort('amount')}
                            >
                              AMOUNT {renderSortIcon(txSort.key === 'amount', txSort.dir)}
                            </button>
                          )}
                        </th>
                        <th>
                          {isReceiptPage ? (
                            <button
                              type="button"
                              className={`sort-header-btn ${receiptSort.key === 'status' ? 'active' : ''}`}
                              onClick={() => toggleReceiptSort('status')}
                            >
                              STATUS {renderSortIcon(receiptSort.key === 'status', receiptSort.dir)}
                            </button>
                          ) : (
                            'STATUS'
                          )}
                        </th>
                        <th>{isReceiptPage ? 'OCR' : 'PAYMENT'}</th>
                        {isReceiptPage && (
                          <th>
                            <button
                              type="button"
                              className={`sort-header-btn ${receiptSort.key === 'category' ? 'active' : ''}`}
                              onClick={() => toggleReceiptSort('category')}
                            >
                              CATEGORY {renderSortIcon(receiptSort.key === 'category', receiptSort.dir)}
                            </button>
                          </th>
                        )}
                        {!isReceiptPage && <th>REFERENCE</th>}
                        <th>ACTIONS</th>
                      </tr>
                    </thead>
                    <tbody>
                      {isReceiptPage ? filteredReceipts.map(receipt => {
                        const processed = receipt.processing_status === 'processed'
                        const failed = receipt.processing_status === 'failed'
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
                            <td>
                              <div className="receipt-name">
                                <span className="receipt-icon"><FileText size={15} /></span>
                                <strong title={receipt.original_filename}>{receipt.original_filename}</strong>
                              </div>
                            </td>
                            <td>{receipt.original_filename.toLowerCase().endsWith('.pdf') ? 'PDF' : 'Image'}</td>
                            <td className="tabular-nums">{new Date(receipt.upload_date).toLocaleDateString('en-IN')}</td>
                            <td className="amount-cell">—</td>
                            <td>
                              <span className={`status-badge ${processed ? 'verified' : failed ? 'failed' : 'pending'}`}>
                                <span />{receipt.processing_status}
                              </span>
                            </td>
                            <td>{processed ? 'Extracted' : failed ? 'Retry OCR' : 'Not scanned'}</td>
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
                              <button className="text-button" type="button" disabled={busy} onClick={() => openReceiptReview(receipt.id)}>
                                <ScanSearch size={13} /> Review
                              </button>
                              <button className="text-button" type="button" disabled={busy} onClick={() => openTransactionForm(receipt.id)}>
                                <PlusCircle size={13} /> Payment
                              </button>
                              <button className="text-button" type="button" disabled={busy} onClick={() => handleDownloadReceipt(receipt)}>
                                <Download size={13} /> Download
                              </button>
                              <button className="text-button danger-text" type="button" disabled={busy} onClick={() => handleDeleteReceipt(receipt)}>
                                <Trash2 size={13} /> Delete
                              </button>
                            </td>
                          </tr>
                        )
                      }) : sortedTransactions.map(transaction => {
                        const busy = actionLoading === `delete-transaction-${transaction.id}`
                        return (
                          <tr key={`transaction-${transaction.id}`}>
                            <td>
                              <div className="receipt-name">
                                <span className="receipt-icon"><IndianRupee size={15} /></span>
                                <strong>{transaction.payer_name || 'Unknown payer'}</strong>
                              </div>
                            </td>
                            <td className="tabular-nums">{transaction.transaction_id || '—'}</td>
                            <td className="tabular-nums">{new Date(transaction.transaction_date).toLocaleDateString('en-IN')}</td>
                            <td className="amount-cell">{formatCurrency(Number(transaction.amount))}</td>
                            <td>
                              <span className={`status-badge ${transaction.duplicate_status ? 'pending' : 'verified'}`}>
                                <span />{transaction.duplicate_status ? 'Possible duplicate' : 'Recorded'}
                              </span>
                            </td>
                            <td>{transaction.payment_method || '—'}</td>
                            <td className="tabular-nums">{transaction.reference_number || '—'}</td>
                            <td className="row-actions">
                              <button className="text-button" type="button" onClick={() => handleEditTransaction(transaction)}>
                                <Edit3 size={13} /> Edit
                              </button>
                              <button className="text-button danger-text" type="button" disabled={busy} onClick={() => handleDeleteTransaction(transaction)}>
                                <Trash2 size={13} /> Delete
                              </button>
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                  {isReceiptPage && filteredReceipts.length === 0 && (
                    <div className="empty-state">No uploaded receipts found. Upload a receipt or clear active filters.</div>
                  )}
                  {!isReceiptPage && sortedTransactions.length === 0 && (
                    <div className="empty-state">No matching transactions found. Add a transaction or run OCR on a receipt.</div>
                  )}
                </div>
                )}

                <div className="table-footer">
                  {isReceiptPage
                    ? <span className="tabular-nums">Showing {filteredReceipts.length} of {receipts.length} receipts</span>
                    : (
                      <div className="pagination">
                        <span className="tabular-nums">Page {page} · {transactions.length} transaction{transactions.length === 1 ? '' : 's'}</span>
                        <div>
                          <button className="secondary-button" type="button" disabled={page <= 1 || dataLoading} onClick={() => setPage(current => current - 1)}>Previous</button>
                          <button className="secondary-button" type="button" disabled={transactions.length < 20 || dataLoading} onClick={() => setPage(current => current + 1)}>Next</button>
                        </div>
                      </div>
                    )}
                </div>
              </section>
            </div>
          )}

          <footer className="footer">© {new Date().getFullYear()} ReceiptIQ. Smart Receipt OCR &amp; Payment Analysis.</footer>
        </div>
      </main>

      {toasts.length > 0 && (
        <div className="toast-stack" aria-live="polite">
          {toasts.map(toast => (
            <div key={toast.id} className={`toast-item ${toast.tone}`}>
              <CheckCircle2 size={16} color={toast.tone === 'success' ? '#15803d' : '#8C7350'} />
              <span>{toast.message}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export default App
