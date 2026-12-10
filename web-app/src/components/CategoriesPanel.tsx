import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { ArrowDown, ArrowUp, Edit3, FolderOpen, Plus, Save, SlidersHorizontal, Sparkles, Trash2, X } from 'lucide-react'
import {
  createCategory,
  deleteCategory,
  downloadReceiptPdfs,
  getCategoryFieldPreset,
  getErrorMessage,
  listTransactions,
  updateCategory,
  updateCategoryFields,
  type CategoryFieldDefinition,
  type Receipt,
  type ReceiptCategory,
  type Transaction,
} from '../services/backend'
import ReceiptHierarchyView from './ReceiptHierarchyView'

interface CategoriesPanelProps {
  categories: ReceiptCategory[]
  receipts?: Receipt[]
  transactions?: Transaction[]
  onChanged: () => void
  onReviewReceipt?: (receiptId: number) => void
  onDownloadReceipt?: (receipt: Receipt) => void
  onDeleteReceipt?: (receipt: Receipt) => void
}

const EMPTY_CATEGORY = { name: '', description: '', color: '#C0A24A' }

function getCurrentIndianFinancialYear(now = new Date()): string {
  const fyStart = now.getMonth() + 1 >= 4 ? now.getFullYear() : now.getFullYear() - 1
  const fyEndShort = String((fyStart + 1) % 100).padStart(2, '0')
  return `FY ${fyStart}/${fyEndShort}`
}

function compareFinancialYears(a: string, b: string): number {
  if (a === b) return 0
  if (a === 'Date Unknown') return 1
  if (b === 'Date Unknown') return -1
  const matchA = a.match(/^FY\s*(\d{4})(?:\/\d{2})?$/)
  const matchB = b.match(/^FY\s*(\d{4})(?:\/\d{2})?$/)
  if (matchA && matchB) {
    return Number(matchB[1]) - Number(matchA[1])
  }
  return a.localeCompare(b)
}

function toFieldKey(label: string, existingKeys: Set<string>): string {
  const base = label
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '') || 'custom_field'
  const normalizedBase = /^[a-z]/.test(base) ? base : `field_${base}`
  if (!existingKeys.has(normalizedBase)) return normalizedBase
  let suffix = 2
  while (existingKeys.has(`${normalizedBase}_${suffix}`)) suffix += 1
  return `${normalizedBase}_${suffix}`
}

function CategoriesPanel({
  categories,
  receipts = [],
  transactions = [],
  onChanged,
  onReviewReceipt,
  onDownloadReceipt,
  onDeleteReceipt,
}: CategoriesPanelProps) {
  const [form, setForm] = useState(EMPTY_CATEGORY)
  const [editingId, setEditingId] = useState<number | null>(null)
  const [configuringCategoryId, setConfiguringCategoryId] = useState<number | null>(null)
  const [selectedFinancialYear, setSelectedFinancialYear] = useState<string>(() => getCurrentIndianFinancialYear())
  const [activeFolderCategoryId, setActiveFolderCategoryId] = useState<number | null>(null)
  const [folderTransactions, setFolderTransactions] = useState<Transaction[]>([])
  const [loadedFolderCategoryId, setLoadedFolderCategoryId] = useState<number | null>(null)
  const [selectedFolderReceiptIds, setSelectedFolderReceiptIds] = useState<number[]>([])
  const [exportingFolder, setExportingFolder] = useState('')
  const [fieldDrafts, setFieldDrafts] = useState<CategoryFieldDefinition[]>([])
  const [newFieldLabel, setNewFieldLabel] = useState('')
  const [newFieldType, setNewFieldType] = useState<CategoryFieldDefinition['data_type']>('text')
  const [newFieldRequired, setNewFieldRequired] = useState(false)
  const [busy, setBusy] = useState(false)
  const [fieldNotice, setFieldNotice] = useState('')
  const [error, setError] = useState('')

  const availableFinancialYears = useMemo(() => {
    const years = new Set<string>([getCurrentIndianFinancialYear()])
    for (const r of receipts) {
      years.add(r.financial_year || 'Date Unknown')
    }
    for (const t of transactions) {
      if (t.financial_year) years.add(t.financial_year)
    }
    return Array.from(years).sort(compareFinancialYears)
  }, [receipts, transactions])

  const fyReceipts = useMemo(
    () => receipts.filter(r => (r.financial_year || 'Date Unknown') === selectedFinancialYear),
    [receipts, selectedFinancialYear],
  )

  const fyTransactions = useMemo(
    () => transactions.filter(t => (t.financial_year || 'Date Unknown') === selectedFinancialYear),
    [transactions, selectedFinancialYear],
  )

  const addedTransactionsCategory = useMemo(
    () => categories.find(c => c.name.trim().toLowerCase() === 'added transactions') ?? null,
    [categories],
  )

  const isAddedTransactionsFolder =
    activeFolderCategoryId !== null && addedTransactionsCategory?.id === activeFolderCategoryId

  useEffect(() => {
    if (!isAddedTransactionsFolder || activeFolderCategoryId === null) {
      return
    }
    let active = true
    const targetCategoryId = activeFolderCategoryId
    listTransactions({ category_id: targetCategoryId, page_size: 100 })
      .then(data => {
        if (active) {
          setFolderTransactions(data)
          setLoadedFolderCategoryId(targetCategoryId)
        }
      })
      .catch(requestError => {
        if (active) {
          setError(getErrorMessage(requestError, 'Could not load Added Transactions.'))
          setLoadedFolderCategoryId(targetCategoryId)
        }
      })
    return () => {
      active = false
    }
  }, [isAddedTransactionsFolder, activeFolderCategoryId, transactions])

  const receiptCountByCategory = useMemo(() => {
    const counts = new Map<number, number>()
    for (const r of fyReceipts) {
      if (r.category_id !== null) {
        counts.set(r.category_id, (counts.get(r.category_id) ?? 0) + 1)
      }
    }
    for (const t of fyTransactions) {
      if (t.category_id !== undefined && t.category_id !== null) {
        counts.set(t.category_id, (counts.get(t.category_id) ?? 0) + 1)
      }
    }
    return counts
  }, [fyReceipts, fyTransactions])

  const folderTransactionsLoading =
    isAddedTransactionsFolder && activeFolderCategoryId !== null && loadedFolderCategoryId !== activeFolderCategoryId

  const visibleFolderTransactions = useMemo(
    () => (
      isAddedTransactionsFolder
        ? folderTransactions.filter(t => (t.financial_year || 'Date Unknown') === selectedFinancialYear)
        : []
    ),
    [isAddedTransactionsFolder, folderTransactions, selectedFinancialYear],
  )

  const folderReceipts = useMemo(() => {
    if (activeFolderCategoryId === null) return fyReceipts
    return fyReceipts.filter(r => r.category_id === activeFolderCategoryId)
  }, [fyReceipts, activeFolderCategoryId])

  function startEditing(category: ReceiptCategory) {
    setEditingId(category.id)
    setForm({ name: category.name, description: category.description, color: category.color })
    setError('')
  }

  function cancelEditing() {
    setEditingId(null)
    setForm(EMPTY_CATEGORY)
    setError('')
  }

  function openFieldConfigurator(category: ReceiptCategory) {
    setConfiguringCategoryId(category.id)
    setFieldDrafts((category.fields || []).map((field, index) => ({
      ...field,
      display_order: index + 1,
    })))
    setFieldNotice('')
    setError('')
  }

  async function saveCategory(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      if (editingId === null) await createCategory(form)
      else await updateCategory(editingId, form)
      cancelEditing()
      onChanged()
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not save this category.'))
    } finally {
      setBusy(false)
    }
  }

  async function removeCategory(category: ReceiptCategory) {
    if (!window.confirm(`Delete "${category.name}"? Receipts in this category will become uncategorized.`)) return
    setBusy(true)
    setError('')
    try {
      await deleteCategory(category.id)
      if (editingId === category.id) cancelEditing()
      if (configuringCategoryId === category.id) {
        setConfiguringCategoryId(null)
        setFieldDrafts([])
      }
      onChanged()
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not delete this category.'))
    } finally {
      setBusy(false)
    }
  }

  function addField() {
    const label = newFieldLabel.trim()
    if (!label) return
    const existingKeys = new Set(fieldDrafts.map(f => f.key))
    const key = toFieldKey(label, existingKeys)
    setFieldDrafts(current => [
      ...current,
      {
        key,
        label,
        data_type: newFieldType,
        enabled: true,
        required: newFieldRequired,
        display_order: current.length + 1,
        extract_by_ocr: true,
        editable: true,
        description: '',
        synonyms: [],
      },
    ])
    setNewFieldLabel('')
    setNewFieldType('text')
    setNewFieldRequired(false)
    setFieldNotice('')
  }

  function updateFieldAt(index: number, patch: Partial<CategoryFieldDefinition>) {
    setFieldDrafts(current => current.map((field, idx) => (idx === index ? { ...field, ...patch } : field)))
    setFieldNotice('')
  }

  function removeFieldAt(index: number) {
    setFieldDrafts(current =>
      current
        .filter((_, idx) => idx !== index)
        .map((field, idx) => ({ ...field, display_order: idx + 1 })),
    )
    setFieldNotice('')
  }

  function moveField(index: number, direction: -1 | 1) {
    const target = index + direction
    if (target < 0 || target >= fieldDrafts.length) return
    setFieldDrafts(current => {
      const next = [...current]
      const [moved] = next.splice(index, 1)
      next.splice(target, 0, moved)
      return next.map((field, idx) => ({ ...field, display_order: idx + 1 }))
    })
    setFieldNotice('')
  }

  async function loadPreset(categoryName: string) {
    setBusy(true)
    setError('')
    try {
      const preset = await getCategoryFieldPreset(categoryName)
      setFieldDrafts(preset.map((field, idx) => ({ ...field, display_order: idx + 1 })))
      setFieldNotice(`Loaded default "${categoryName}" fields. Click Save Field Configuration to persist.`)
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not load field preset.'))
    } finally {
      setBusy(false)
    }
  }

  async function saveFieldConfiguration() {
    if (configuringCategoryId === null) return
    setBusy(true)
    setError('')
    setFieldNotice('')
    try {
      const normalized = fieldDrafts.map((field, idx) => ({
        ...field,
        label: field.label.trim() || field.key,
        display_order: idx + 1,
      }))
      await updateCategoryFields(configuringCategoryId, normalized)
      setFieldNotice('Category field configuration saved.')
      onChanged()
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not save category fields.'))
    } finally {
      setBusy(false)
    }
  }

  const configuringCategory = categories.find(c => c.id === configuringCategoryId) || null

  return (
    <section className="panel categories-panel page-enter">
      <div className="section-heading">
        <div>
          <h2>Receipt Categories &amp; Field Configurations</h2>
          <p>Create categories (such as Temple, Shopping, Restaurant) and configure their OCR &amp; review fields before uploading receipts.</p>
        </div>
        <div className="row-actions" style={{ alignItems: 'center' }}>
          <label className="engine-choice" style={{ flexDirection: 'row', alignItems: 'center', gap: '8px' }}>
            <span>Financial Year:</span>
            <select
              aria-label="Financial Year"
              value={selectedFinancialYear}
              onChange={event => {
                setSelectedFinancialYear(event.target.value)
                setSelectedFolderReceiptIds([])
              }}
            >
              {availableFinancialYears.map(fy => (
                <option key={fy} value={fy}>
                  {fy}
                </option>
              ))}
            </select>
          </label>
          <span className="period-tag tabular-nums">{categories.length} configured</span>
        </div>
      </div>
      {error && <div className="app-alert" role="alert" style={{ marginTop: '14px' }}>{error}</div>}
      <form className="category-form" onSubmit={event => void saveCategory(event)}>
        <label>
          Category name
          <input
            required
            maxLength={80}
            value={form.name}
            onChange={event => setForm(current => ({ ...current, name: event.target.value }))}
            placeholder="e.g. Temple, Shopping, Medical"
          />
        </label>
        <label>
          Description
          <input
            maxLength={500}
            value={form.description}
            onChange={event => setForm(current => ({ ...current, description: event.target.value }))}
            placeholder="Optional description"
          />
        </label>
        <label className="category-color-label">
          Color
          <input
            type="color"
            value={form.color}
            onChange={event => setForm(current => ({ ...current, color: event.target.value }))}
            aria-label="Category color"
          />
        </label>
        <button className="primary-button" type="submit" disabled={busy}>
          {editingId === null ? <Plus size={15} /> : <Save size={15} />}
          {busy ? 'Saving…' : editingId === null ? 'Add category' : 'Save changes'}
        </button>
        {editingId !== null && (
          <button className="secondary-button" type="button" disabled={busy} onClick={cancelEditing}>
            <X size={14} /> Cancel
          </button>
        )}
      </form>

      <div className="category-list">
        {categories.map(category => {
          const folderCount = receiptCountByCategory.get(category.id) ?? 0
          const isFolderOpen = activeFolderCategoryId === category.id
          return (
            <article className="category-card" key={category.id}>
              <span className="category-swatch" style={{ backgroundColor: category.color }} />
              <div>
                <strong>{category.name}</strong>
                <p>
                  {category.description || 'No description'} · {(category.fields || []).length} configured field(s) · {folderCount}{' '}
                  {category.name.trim().toLowerCase() === 'added transactions' ? 'transaction(s)' : 'receipt(s)'}
                </p>
              </div>
              <div className="row-actions">
                <button
                  className={isFolderOpen ? 'primary-button' : 'secondary-button'}
                  style={{ padding: '7px 11px', fontSize: '11.5px' }}
                  type="button"
                  disabled={busy}
                  onClick={() => setActiveFolderCategoryId(isFolderOpen ? null : category.id)}
                >
                  <FolderOpen size={13} /> {isFolderOpen ? 'Close Folder' : `Open Folder (${folderCount})`}
                </button>
                <button className="secondary-button" style={{ padding: '7px 11px', fontSize: '11.5px' }} type="button" disabled={busy} onClick={() => openFieldConfigurator(category)}>
                  <SlidersHorizontal size={13} /> Configure Fields
                </button>
                <button className="text-button" type="button" disabled={busy} onClick={() => startEditing(category)}>
                  <Edit3 size={13} /> Edit
                </button>
                <button className="text-button danger-text" type="button" disabled={busy} onClick={() => void removeCategory(category)}>
                  <Trash2 size={13} /> Delete
                </button>
              </div>
            </article>
          )
        })}
        {categories.length === 0 && <div className="empty-state">No categories yet. Add one above (e.g. Temple, Shopping, Restaurant).</div>}
      </div>

      {activeFolderCategoryId !== null && (
        <div className="category-fields-editor" style={{ marginTop: '18px' }}>
          <div className="section-heading">
            <div>
              <h3>
                {categories.find(c => c.id === activeFolderCategoryId)?.name ?? 'Category'} Folder
              </h3>
              <p>
                {isAddedTransactionsFolder
                  ? 'Manually added transactions saved under this category.'
                  : 'Receipts organized by entity under this category.'}
              </p>
            </div>
            <button
              type="button"
              className="secondary-button"
              onClick={() => setActiveFolderCategoryId(null)}
            >
              <X size={14} /> Close Folder
            </button>
          </div>
          {isAddedTransactionsFolder ? (
            folderTransactionsLoading ? (
              <div className="loading-message" role="status">Loading transactions…</div>
            ) : visibleFolderTransactions.length > 0 ? (
              <div className="table-wrapper">
                <table className="line-items-table">
                  <thead>
                    <tr>
                      <th>Payer / Description</th>
                      <th>Transaction ID</th>
                      <th>Date</th>
                      <th>Payment Method</th>
                      <th>Reference</th>
                      <th>Amount</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visibleFolderTransactions.map(txn => (
                      <tr key={txn.id}>
                        <td>{txn.payer_name || '—'}</td>
                        <td>{txn.transaction_id || '—'}</td>
                        <td className="tabular-nums">{new Date(txn.transaction_date).toLocaleDateString('en-IN')}</td>
                        <td>{txn.payment_method || '—'}</td>
                        <td>{txn.reference_number || '—'}</td>
                        <td className="tabular-nums">
                          {new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' }).format(Number(txn.amount))}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="empty-state">No manually added transactions in this financial year.</div>
            )
          ) : folderReceipts.length > 0 ? (
            <ReceiptHierarchyView
              receipts={folderReceipts}
              categories={categories}
              selectedReceiptIds={selectedFolderReceiptIds}
              actionLoading={exportingFolder}
              onToggleReceipt={(rid, checked) =>
                setSelectedFolderReceiptIds(cur =>
                  checked ? (cur.includes(rid) ? cur : [...cur, rid]) : cur.filter(id => id !== rid),
                )
              }
              onToggleMany={(rids, checked) =>
                setSelectedFolderReceiptIds(cur =>
                  checked
                    ? Array.from(new Set([...cur, ...rids]))
                    : cur.filter(id => !rids.includes(id)),
                )
              }
              onReviewReceipt={rid => onReviewReceipt?.(rid)}
              onDownloadReceipt={receipt => onDownloadReceipt?.(receipt)}
              onDeleteReceipt={receipt => onDeleteReceipt?.(receipt)}
              onExportEntityPdf={async receiptIds => {
                setExportingFolder('export-pdf')
                setError('')
                try {
                  await downloadReceiptPdfs(receiptIds, false, {})
                } catch (requestError) {
                  setError(getErrorMessage(requestError, 'Could not export entity PDF.'))
                } finally {
                  setExportingFolder('')
                }
              }}
              onExportCategoryPdf={async (_categoryId, _name, receiptIds) => {
                setExportingFolder('export-pdf')
                setError('')
                try {
                  await downloadReceiptPdfs(receiptIds, false, {})
                } catch (requestError) {
                  setError(getErrorMessage(requestError, 'Could not export category PDF.'))
                } finally {
                  setExportingFolder('')
                }
              }}
              onEntityUpdated={onChanged}
            />
          ) : (
            <div className="empty-state">No receipts uploaded in this category yet.</div>
          )}
        </div>
      )}

      {configuringCategory && (
        <div className="category-fields-editor">
          <div className="section-heading">
            <div>
              <h3>Configure Fields for &ldquo;{configuringCategory.name}&rdquo;</h3>
              <p>Changes apply to OCR extraction and review forms for receipts in this category.</p>
            </div>
            <div className="row-actions">
              <button
                className="secondary-button"
                type="button"
                disabled={busy}
                onClick={() => void loadPreset(configuringCategory.name)}
              >
                <Sparkles size={14} /> Load Default Preset
              </button>
              <button
                className="secondary-button"
                type="button"
                disabled={busy}
                onClick={() => {
                  setConfiguringCategoryId(null)
                  setFieldDrafts([])
                }}
              >
                <X size={14} /> Close
              </button>
            </div>
          </div>

          {fieldNotice && <p className="saved-text" style={{ margin: 0, fontSize: '12px' }}>{fieldNotice}</p>}

          <div className="table-wrapper">
            <table className="line-items-table">
              <thead>
                <tr>
                  <th>Order</th>
                  <th>Field Name</th>
                  <th>Key</th>
                  <th>Type</th>
                  <th>Enabled</th>
                  <th>Required</th>
                  <th>OCR</th>
                  <th>Editable</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {fieldDrafts.map((field, index) => (
                  <tr key={`${field.key}-${index}`}>
                    <td className="tabular-nums">{index + 1}</td>
                    <td>
                      <input
                        type="text"
                        value={field.label}
                        onChange={event => updateFieldAt(index, { label: event.target.value })}
                      />
                    </td>
                    <td><code style={{ color: '#8C7350', fontSize: '11.5px' }}>{field.key}</code></td>
                    <td>
                      <select
                        value={field.data_type}
                        onChange={event => updateFieldAt(index, {
                          data_type: event.target.value as CategoryFieldDefinition['data_type'],
                        })}
                      >
                        <option value="text">Text</option>
                        <option value="currency">Currency</option>
                        <option value="number">Number</option>
                        <option value="date">Date</option>
                      </select>
                    </td>
                    <td>
                      <input
                        type="checkbox"
                        checked={field.enabled !== false}
                        onChange={event => updateFieldAt(index, { enabled: event.target.checked })}
                        aria-label={`Enabled ${field.label}`}
                      />
                    </td>
                    <td>
                      <input
                        type="checkbox"
                        checked={field.required}
                        onChange={event => updateFieldAt(index, { required: event.target.checked })}
                        aria-label={`Required ${field.label}`}
                      />
                    </td>
                    <td>
                      <input
                        type="checkbox"
                        checked={field.extract_by_ocr}
                        onChange={event => updateFieldAt(index, { extract_by_ocr: event.target.checked })}
                        aria-label={`Extract by OCR ${field.label}`}
                      />
                    </td>
                    <td>
                      <input
                        type="checkbox"
                        checked={field.editable}
                        onChange={event => updateFieldAt(index, { editable: event.target.checked })}
                        aria-label={`Editable ${field.label}`}
                      />
                    </td>
                    <td className="row-actions">
                      <button className="text-button" type="button" disabled={index === 0} onClick={() => moveField(index, -1)} aria-label="Move field up">
                        <ArrowUp size={13} />
                      </button>
                      <button className="text-button" type="button" disabled={index === fieldDrafts.length - 1} onClick={() => moveField(index, 1)} aria-label="Move field down">
                        <ArrowDown size={13} />
                      </button>
                      <button className="text-button danger-text" type="button" onClick={() => removeFieldAt(index)}>
                        <Trash2 size={13} /> Remove
                      </button>
                    </td>
                  </tr>
                ))}
                {fieldDrafts.length === 0 && (
                  <tr>
                    <td colSpan={8} className="empty-state">No fields configured yet. Add fields below or load a preset.</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          <div className="category-add-field-row">
            <input
              type="text"
              className="filter-input"
              placeholder="New field name (e.g. Festival Name)"
              value={newFieldLabel}
              onChange={event => setNewFieldLabel(event.target.value)}
            />
            <select
              className="filter-input"
              value={newFieldType}
              onChange={event => setNewFieldType(event.target.value as CategoryFieldDefinition['data_type'])}
            >
              <option value="text">Text</option>
              <option value="currency">Currency</option>
              <option value="number">Number</option>
              <option value="date">Date</option>
            </select>
            <label className="cloud-consent" style={{ margin: 0 }}>
              <input
                type="checkbox"
                checked={newFieldRequired}
                onChange={event => setNewFieldRequired(event.target.checked)}
              />
              Required
            </label>
            <button className="secondary-button" type="button" onClick={addField}>
              <Plus size={14} /> Add Field
            </button>
            <button className="primary-button" type="button" disabled={busy} onClick={() => void saveFieldConfiguration()}>
              <Save size={14} /> {busy ? 'Saving…' : 'Save Field Configuration'}
            </button>
          </div>
        </div>
      )}
    </section>
  )
}

export default CategoriesPanel
