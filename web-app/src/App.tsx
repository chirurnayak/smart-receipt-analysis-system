<<<<<<< HEAD

import { useMemo, useState } from 'react';
import './App.css';

type Receipt = {
  id: number;
  name: string;
  category: string;
  date: string;
  amount: number;
  status: string;
  method: string;
};

const initialReceipts: Receipt[] = [
  { id: 1, name: 'Stationery Purchase', category: 'Education', date: '2026-11-22', amount: 1250, status: 'Verified', method: 'UPI' },
  { id: 2, name: 'Event Decoration', category: 'Events', date: '2026-11-21', amount: 3500, status: 'Verified', method: 'Bank Transfer' },
  { id: 3, name: 'Printing Charges', category: 'Printing', date: '2026-11-20', amount: 850, status: 'Pending', method: 'UPI' },
  { id: 4, name: 'Food and Refreshments', category: 'Food', date: '2026-11-19', amount: 4200, status: 'Verified', method: 'Cash' },
  { id: 5, name: 'Project Materials', category: 'Education', date: '2026-11-18', amount: 2100, status: 'Pending', method: 'UPI' },
  { id: 6, name: 'Transportation', category: 'Travel', date: '2026-11-17', amount: 1800, status: 'Verified', method: 'Cash' },
];
=======
import { useEffect, useMemo, useState, type FormEvent } from 'react'
import AuthPanel from './components/AuthPanel'
import AnalyticsDashboard from './components/AnalyticsDashboard'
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
  getAnalyticsSummary,
  getCategoryAnalytics,
  getCurrentUser,
  getErrorMessage,
  getPaymentMethods,
  listReceipts,
  listCategories,
  listTransactions,
  updateTransaction,
  type CategoryAnalytics,
  type AnalyticsSummary,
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
>>>>>>> 9178d6f (Removed Analytics)

const formatCurrency = (amount: number) =>
  new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 0,
  }).format(amount);

function App() {
<<<<<<< HEAD
  const [receipts, setReceipts] = useState(initialReceipts);
  const [activePage, setActivePage] = useState('Dashboard');
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('All');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [showUpload, setShowUpload] = useState(false);

  const total = receipts.reduce((sum, receipt) => sum + receipt.amount, 0);
  const verified = receipts.filter(r => r.status === 'Verified').length;
  const pending = receipts.filter(r => r.status === 'Pending').length;

  const filteredReceipts = useMemo(() => {
    return receipts.filter(receipt => {
      const matchesSearch =
        receipt.name.toLowerCase().includes(search.toLowerCase()) ||
        receipt.category.toLowerCase().includes(search.toLowerCase());

      const matchesCategory =
        category === 'All' || receipt.category === category;

      return matchesSearch && matchesCategory;
    });
  }, [receipts, search, category]);
=======
  const [user, setUser] = useState<User | null>(null)
  const [authChecking, setAuthChecking] = useState(() => hasValidStoredToken())
  const [receipts, setReceipts] = useState<Receipt[]>([])
  const [receiptSearchResults, setReceiptSearchResults] = useState<Receipt[] | null>(null)
  const [receiptFiltersApplied, setReceiptFiltersApplied] = useState<ReceiptFilters>({})
  const [categories, setCategories] = useState<ReceiptCategory[]>([])
  const [categoryAnalytics, setCategoryAnalytics] = useState<CategoryAnalytics[]>([])
  const [transactions, setTransactions] = useState<Transaction[]>([])
  const [summary, setSummary] = useState<AnalyticsSummary | null>(null)
  const [paymentMethods, setPaymentMethods] = useState<PaymentMethodSummary[]>([])
  const [activePage, setActivePage] = useState(() => {
    const savedPage = sessionStorage.getItem('receiptiq_active_page')
    if (savedPage && ['Dashboard', 'Upload Receipt', 'All Receipts', 'Categories', 'OCR Review', 'Analytics'].includes(savedPage)) {
      return savedPage
    }
    return 'Dashboard'
  })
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
        getCategoryAnalytics(dateFilters),
      ])
        .then(([receiptData, categoryData, analyticsData, methods, categoryStats]) => {
          if (!active) return
          setReceipts(receiptData)
          setCategories(categoryData)
          setSummary(analyticsData)
          setPaymentMethods(methods)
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
  }, [user, dateFrom, dateTo, threshold, refreshVersion])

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
>>>>>>> 9178d6f (Removed Analytics)

  const navigation = [
    { name: 'Dashboard', icon: '▦' },
    { name: 'Upload Receipt', icon: '⇧' },
    { name: 'All Receipts', icon: '▤' },
    { name: 'Categories', icon: '◉' },
    { name: 'OCR Review', icon: '⌕' },
    { name: 'Analytics', icon: '◫' },
<<<<<<< HEAD
    { name: 'Reports', icon: '▧' },
  ];

  const handleUpload = () => {
    if (!selectedFile) {
      alert('Please select a receipt file first.');
      return;
    }

    const newReceipt: Receipt = {
      id: Date.now(),
      name: selectedFile.name.replace(/\.[^/.]+$/, ''),
      category: 'Uncategorized',
      date: new Date().toISOString().slice(0, 10),
      amount: 0,
      status: 'Pending',
      method: 'Not specified',
    };
=======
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
>>>>>>> 9178d6f (Removed Analytics)

    setReceipts(previous => [newReceipt, ...previous]);
    setSelectedFile(null);
    setShowUpload(false);
    setActivePage('All Receipts');
    alert('Receipt uploaded successfully! Please review its details.');
  };

<<<<<<< HEAD
  const exportCSV = () => {
    const headings = ['Receipt', 'Category', 'Date', 'Amount', 'Status', 'Method'];
    const rows = receipts.map(r =>
      [r.name, r.category, r.date, r.amount, r.status, r.method]
        .map(value => `"${String(value).replace(/"/g, '""')}"`)
        .join(',')
    );
=======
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
>>>>>>> 9178d6f (Removed Analytics)

    const csv = [headings.join(','), ...rows].join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'receipt-report.csv';
    link.click();
    URL.revokeObjectURL(url);
  };

<<<<<<< HEAD
  const pageTitle = activePage === 'Dashboard'
    ? 'Dashboard'
    : activePage;
=======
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
>>>>>>> 9178d6f (Removed Analytics)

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
                setActivePage(item.name);
                setShowUpload(item.name === 'Upload Receipt');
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
            <button onClick={() => alert('ReceiptIQ Support')}>Get Help →</button>
          </div>

          <div className="profile">
            <div className="avatar">A</div>
            <div className="profile-info">
              <strong>Admin User</strong>
              <span>Administrator</span>
            </div>
            <span className="profile-menu">•••</span>
          </div>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <div className="breadcrumb">
            <span>Workspace</span>
            <span>/</span>
            <strong>{pageTitle}</strong>
          </div>
          <div className="topbar-right">
            <span className="date-label">
              {new Date().toLocaleDateString('en-IN', {
                day: 'numeric',
                month: 'short',
                year: 'numeric',
              })}
            </span>
            <button className="notification" aria-label="Notifications">♧</button>
            <div className="avatar small-avatar">A</div>
          </div>
        </header>

        <div className="page-content">
          <section className="welcome-section">
            <div>
              <p className="eyebrow">OVERVIEW</p>
              <h1>{pageTitle === 'Dashboard' ? 'Good day, Admin 👋' : pageTitle}</h1>
              <p className="subtitle">
                {pageTitle === 'Dashboard'
                  ? 'Here is what is happening with your receipts today.'
                  : `Manage and monitor your ${pageTitle.toLowerCase()} efficiently.`}
              </p>
            </div>

            <button
              className="primary-button"
              onClick={() => {
                setActivePage('Upload Receipt');
                setShowUpload(true);
              }}
            >
              <span>＋</span> Upload Receipt
            </button>
          </section>

<<<<<<< HEAD
          {activePage === 'Upload Receipt' || showUpload ? (
            <section className="panel upload-panel">
              <div className="section-heading">
                <div>
                  <h2>Upload a Receipt</h2>
                  <p>Add a receipt image or PDF to your records.</p>
                </div>
                <button className="close-button" onClick={() => {
                  setShowUpload(false);
                  setActivePage('Dashboard');
                }}>✕</button>
              </div>

              <label className="upload-zone">
                <input
                  type="file"
                  accept="image/*,.pdf"
                  onChange={e => setSelectedFile(e.target.files?.[0] || null)}
                />
                <div className="upload-symbol">↑</div>
                <h3>{selectedFile ? selectedFile.name : 'Drag and drop your receipt here'}</h3>
                <p>Or click to browse files</p>
                <span>Supported formats: JPG, PNG, PDF</span>
              </label>

              {selectedFile && (
                <div className="selected-file">
                  <span>📄 {selectedFile.name}</span>
                  <button onClick={() => setSelectedFile(null)}>Remove</button>
                </div>
              )}

              <div className="upload-actions">
                <button className="secondary-button" onClick={() => setSelectedFile(null)}>Clear</button>
                <button className="primary-button" onClick={handleUpload}>Upload Receipt →</button>
              </div>
              <p className="notice">
                Note: Uploaded receipts are added as pending records. OCR and automatic payment extraction will be integrated in a later stage.
              </p>
            </section>
          ) : activePage === 'Reports' ? (
            <section className="panel report-panel">
              <div className="section-heading">
                <div>
                  <h2>Financial Reports</h2>
                  <p>Export your receipt records for further analysis.</p>
                </div>
              </div>
              <div className="report-summary">
                <div><span>Total receipts</span><strong>{receipts.length}</strong></div>
                <div><span>Total recorded amount</span><strong>{formatCurrency(total)}</strong></div>
                <div><span>Verified records</span><strong>{verified}</strong></div>
              </div>
              <button className="primary-button" onClick={exportCSV}>↓ Download CSV Report</button>
            </section>
          ) : (
            <>
=======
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
          ) : activePage === 'Analytics' ? (
            <AnalyticsDashboard
              categories={categories}
              refreshVersion={refreshVersion}
              onAddTransaction={() => openTransactionForm()}
              onEditTransaction={handleEditTransaction}
              onDeleteTransaction={handleDeleteTransaction}
            />
          ) : (
            <>
              {activePage === 'Dashboard' && (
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
                </section>
              )}

>>>>>>> 9178d6f (Removed Analytics)
              {activePage === 'Dashboard' && (
                <>
                  <section className="stats-grid">
                    <div className="stat-card">
                      <div className="stat-top">
                        <span>Total Payments</span>
                        <span className="stat-icon blue">₹</span>
                      </div>
                      <h2>{formatCurrency(total)}</h2>
                      <p className="stat-foot">Across all recorded receipts</p>
                    </div>

<<<<<<< HEAD
                    <div className="stat-card">
                      <div className="stat-top">
                        <span>Total Receipts</span>
                        <span className="stat-icon purple">▤</span>
                      </div>
                      <h2>{receipts.length}</h2>
                      <p className="stat-foot">Uploaded receipt records</p>
                    </div>

                    <div className="stat-card">
                      <div className="stat-top">
                        <span>Verified Receipts</span>
                        <span className="stat-icon green">✓</span>
                      </div>
                      <h2>{verified}</h2>
                      <p className="stat-foot">Successfully reviewed</p>
                    </div>

                    <div className="stat-card">
                      <div className="stat-top">
                        <span>Pending Review</span>
                        <span className="stat-icon orange">◷</span>
                      </div>
                      <h2>{pending}</h2>
                      <p className="stat-foot">Awaiting verification</p>
                    </div>
                  </section>

                  <section className="analytics-grid">
                    <div className="panel chart-panel">
                      <div className="section-heading">
                        <div>
                          <h2>Payment Overview</h2>
                          <p>Recorded payment amounts by category</p>
                        </div>
                        <span className="period-tag">ALL TIME</span>
                      </div>

                      <div className="bar-chart">
                        {['Education', 'Events', 'Printing', 'Food', 'Travel'].map((name, index) => {
                          const amount = receipts
                            .filter(r => r.category === name)
                            .reduce((sum, r) => sum + r.amount, 0);
                          const maxAmount = Math.max(
                            1,
                            ...['Education', 'Events', 'Printing', 'Food', 'Travel'].map(c =>
                              receipts.filter(r => r.category === c)
                                .reduce((sum, r) => sum + r.amount, 0)
                            )
                          );

                          return (
                            <div className="bar-item" key={name}>
                              <div className="bar-value">{formatCurrency(amount)}</div>
                              <div className="bar-track">
                                <div
                                  className={`bar-fill bar-${index}`}
                                  style={{ height: `${Math.max(4, (amount / maxAmount) * 100)}%` }}
                                />
                              </div>
                              <span>{name}</span>
                            </div>
                          );
                        })}
                      </div>
                    </div>

                    <div className="panel breakdown-panel">
                      <div className="section-heading">
                        <div>
                          <h2>Receipt Status</h2>
                          <p>Verification summary</p>
                        </div>
                      </div>
                      <div className="status-circle">
                        <div>
                          <strong>{receipts.length}</strong>
                          <span>Total</span>
                        </div>
                      </div>
                      <div className="status-legend">
                        <div><span className="legend-dot verified-dot" /> Verified <strong>{verified}</strong></div>
                        <div><span className="legend-dot pending-dot" /> Pending <strong>{pending}</strong></div>
                      </div>
                    </div>
                  </section>
                </>
=======
              {activePage === 'Dashboard' && (
                <section className="panel category-analytics-panel">
                  <div className="section-heading">
                    <div><h2>Category spending</h2><p>Confirmed receipt totals only; incomplete receipts are listed separately.</p></div>
                    <button className="text-button" onClick={() => setActivePage('Categories')}>Manage categories →</button>
                  </div>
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
                        </article>
                      )
                    })}
                    {categoryAnalytics.length === 0 && <div className="empty-state">No receipts match this date range.</div>}
                  </div>
                </section>
>>>>>>> 9178d6f (Removed Analytics)
              )}

              <section className="panel receipts-panel">
                <div className="section-heading">
                  <div>
<<<<<<< HEAD
                    <h2>{activePage === 'Analytics' ? 'Payment Records' : 'Recent Receipts'}</h2>
                    <p>View and manage your receipt transactions.</p>
=======
                    <h2>{isReceiptPage ? 'Uploaded Receipts' : 'Recent Transactions'}</h2>
                    <p>{isReceiptPage ? 'Scan, download, or remove your uploaded receipt files.' : 'Search, filter, edit, and manage your transactions.'}</p>
                  </div>
                  <div className="section-actions">
                    {!isReceiptPage && <button className="secondary-button" onClick={() => openTransactionForm()}>＋ Add transaction</button>}
                    {!isReceiptPage && <button className="text-button" onClick={() => setActivePage('All Receipts')}>View receipts →</button>}
>>>>>>> 9178d6f (Removed Analytics)
                  </div>
                  <button className="text-button" onClick={() => setActivePage('All Receipts')}>
                    View all →
                  </button>
                </div>

                <div className="table-controls">
                  <div className="search-box">
                    <span>⌕</span>
                    <input
                      placeholder="Search receipts..."
                      value={search}
                      onChange={e => setSearch(e.target.value)}
                    />
                  </div>
<<<<<<< HEAD
                  <select value={category} onChange={e => setCategory(e.target.value)}>
                    <option value="All">All Categories</option>
                    <option value="Education">Education</option>
                    <option value="Events">Events</option>
                    <option value="Printing">Printing</option>
                    <option value="Food">Food</option>
                    <option value="Travel">Travel</option>
                  </select>
                  <button className="secondary-button export-button" onClick={exportCSV}>
                    ↓ Export
                  </button>
=======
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
>>>>>>> 9178d6f (Removed Analytics)
                </div>

                <div className="table-wrapper">
                  <table>
                    <thead>
                      <tr>
<<<<<<< HEAD
                        <th>RECEIPT NAME</th>
                        <th>CATEGORY</th>
                        <th>DATE</th>
                        <th>AMOUNT</th>
                        <th>STATUS</th>
                        <th>PAYMENT</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredReceipts.map(receipt => (
                        <tr key={receipt.id}>
                          <td>
                            <div className="receipt-name">
                              <span className="receipt-icon">▤</span>
                              <strong>{receipt.name}</strong>
                            </div>
                          </td>
                          <td><span className="category-tag">{receipt.category}</span></td>
                          <td>{new Date(receipt.date + 'T00:00:00').toLocaleDateString('en-IN')}</td>
                          <td className="amount-cell">{formatCurrency(receipt.amount)}</td>
                          <td>
                            <span className={`status-badge ${receipt.status.toLowerCase()}`}>
                              <span />{receipt.status}
                            </span>
                          </td>
                          <td>{receipt.method}</td>
                        </tr>
                      ))}
=======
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
>>>>>>> 9178d6f (Removed Analytics)
                    </tbody>
                  </table>
                  {filteredReceipts.length === 0 && (
                    <div className="empty-state">No matching receipts found.</div>
                  )}
                </div>
                <div className="table-footer">
                  Showing {filteredReceipts.length} of {receipts.length} receipts
                </div>
              </section>
            </>
          )}
          <footer className="footer">
            © 2026 ReceiptIQ. Smart Receipt Scanning & Payment Analysis.
          </footer>
        </div>
      </main>
    </div>
  );
}

export default App;
