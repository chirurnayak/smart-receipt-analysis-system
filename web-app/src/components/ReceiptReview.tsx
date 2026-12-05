import axios from 'axios'
import { useEffect, useMemo, useState } from 'react'
import {
  Calendar,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  FileText,
  RotateCw,
  Save,
  ScanSearch,
  ZoomIn,
  ZoomOut,
} from 'lucide-react'
import {
  downloadReceipt,
  downloadReceiptExcels,
  downloadReceiptPdfs,
  getErrorMessage,
  getReceiptExtraction,
  getReceiptPreview,
  scanReceipt,
  saveReceiptExtraction,
  type ExtractedField,
  type OcrLanguage,
  type OcrResult,
  type Receipt,
  type ReceiptLineItem,
} from '../services/backend'

const EXTRACTION_SECTIONS = [
  { id: 'merchant_information', title: 'A. Merchant Information' },
  { id: 'transaction_information', title: 'B. Transaction Information' },
  { id: 'financial_summary', title: 'C. Financial Summary' },
  { id: 'additional_information', title: 'D. Additional Information' },
  { id: 'other_extracted_information', title: 'E. Other Extracted Information' },
] as const

const VALID_SECTIONS = new Set<string>(EXTRACTION_SECTIONS.map(section => section.id))

function inferFieldSection(key: string, label: string): string {
  const normalized = key.trim().toLowerCase()
  const combined = `${normalized} ${label.toLowerCase()}`
  if (/(temple_name|temple_address|organization_name|merchant|shop|store|vendor|address|phone|tel|gstin|email|website)/.test(combined)) {
    return 'merchant_information'
  }
  if (/(subtotal|discount|tax|gst|cgst|sgst|igst|vat|charge|total|cash|change|balance|amount)/.test(combined)) {
    return 'financial_summary'
  }
  if (/(receipt|invoice|bill|date|time|payment|method|txn|transaction|ref|approval|card|upi|payer|customer|donor)/.test(combined)) {
    return 'transaction_information'
  }
  if (/(note|term|condition|footer|remark|policy|thank|secretary|acknowledg|type)/.test(combined)) {
    return 'additional_information'
  }
  return 'other_extracted_information'
}

function toDateInputValue(value: string | null): string {
  if (!value) return ''
  const trimmed = value.trim()
  if (/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) return trimmed
  const dmy = trimmed.match(/^(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})$/)
  if (!dmy) return ''
  const day = dmy[1].padStart(2, '0')
  const month = dmy[2].padStart(2, '0')
  const year = dmy[3].length === 2 ? `20${dmy[3]}` : dmy[3]
  return `${year}-${month}-${day}`
}

function isNotFound(error: unknown): boolean {
  return axios.isAxiosError(error) && error.response?.status === 404
}

interface ReceiptReviewProps {
  receipts: Receipt[]
  initialReceiptId: number | null
  onReceiptSelected: (receiptId: number | null) => void
  onSaved: () => void
}

export default function ReceiptReview({
  receipts,
  initialReceiptId,
  onReceiptSelected,
  onSaved,
}: ReceiptReviewProps) {
  const [selectedReceiptId, setSelectedReceiptId] = useState<number | null>(initialReceiptId)
  const receiptId = useMemo(() => {
    if (selectedReceiptId !== null && receipts.some(receipt => receipt.id === selectedReceiptId)) {
      return selectedReceiptId
    }
    return receipts[0]?.id ?? null
  }, [receipts, selectedReceiptId])
  const [language, setLanguage] = useState<OcrLanguage>('eng+kan')
  const [result, setResult] = useState<OcrResult | null>(null)
  const [fields, setFields] = useState<ExtractedField[]>([])
  const [items, setItems] = useState<ReceiptLineItem[]>([])
  const [previewUrl, setPreviewUrl] = useState<string | null>(null)
  const [zoom, setZoom] = useState(1)
  const [rotation, setRotation] = useState(0)
  const [includeRawText, setIncludeRawText] = useState(false)
  const [working, setWorking] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const selectedReceipt = useMemo(
    () => receipts.find(receipt => receipt.id === receiptId) ?? null,
    [receipts, receiptId],
  )
  const isPdf = Boolean(selectedReceipt?.original_filename.toLowerCase().endsWith('.pdf'))

  useEffect(() => {
    let active = true
    let objectUrl: string | null = null

    async function loadReceiptData() {
      if (receiptId === null) return
      try {
        const previewBlob = await getReceiptPreview(receiptId)
        const nextObjectUrl = URL.createObjectURL(previewBlob)
        if (active) {
          objectUrl = nextObjectUrl
          setPreviewUrl(nextObjectUrl)
        } else {
          URL.revokeObjectURL(nextObjectUrl)
        }
      } catch (requestError) {
        if (active) setError(getErrorMessage(requestError, 'Could not display the original document.'))
      }

      try {
        const existing = await getReceiptExtraction(receiptId)
        if (active) {
          setResult(existing)
          setFields(existing.fields)
          setItems(existing.items)
        }
      } catch (requestError) {
        if (active && !isNotFound(requestError)) {
          setError(getErrorMessage(requestError, 'Could not load saved OCR results.'))
        }
      }
    }

    void loadReceiptData()
    return () => {
      active = false
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [receiptId])

  async function runOcr() {
    if (receiptId === null) return
    setWorking('ocr')
    setError('')
    setNotice('')
    try {
      const data = await scanReceipt(receiptId, language)
      setResult(data)
      setFields(data.fields)
      setItems(data.items)
      setNotice('OCR extraction completed.')
      onSaved()
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'OCR processing failed.'))
    } finally {
      setWorking('')
    }
  }

  async function saveCorrections() {
    if (receiptId === null || !result) return
    setWorking('save')
    setError('')
    setNotice('')
    try {
      const payloadFields = fields.map(field => ({
        ...field,
        value: field.value?.trim() || null,
        confidence: field.value?.trim() ? field.confidence : ('not_found' as const),
      }))
      const saved = await saveReceiptExtraction(receiptId, {
        template_id: result.template_id ?? null,
        fields: payloadFields,
        items,
      })
      setResult(saved)
      setFields(saved.fields)
      setItems(saved.items)
      setNotice('Corrected extraction saved.')
      onSaved()
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not save corrections.'))
    } finally {
      setWorking('')
    }
  }

  function updateFieldValue(key: string, value: string) {
    setFields(current =>
      current.map(field =>
        field.key === key
          ? {
              ...field,
              value: value || null,
              confidence: value.trim() ? 'manual' : 'not_found',
            }
          : field,
      ),
    )
    setResult(current => current ? { ...current, saved: false } : current)
  }

  function updateItem(index: number, patch: Partial<ReceiptLineItem>) {
    setItems(current =>
      current.map((item, itemIndex) =>
        itemIndex === index ? { ...item, ...patch, confidence: 'manual' } : item,
      ),
    )
    setResult(current => current ? { ...current, saved: false } : current)
  }

  function addItem() {
    setItems(current => [
      ...current,
      {
        description: '',
        category: null,
        quantity: null,
        unit_price: null,
        total: null,
        confidence: 'manual',
      },
    ])
    setResult(current => current ? { ...current, saved: false } : current)
  }

  function removeItem(index: number) {
    setItems(current => current.filter((_, itemIndex) => itemIndex !== index))
    setResult(current => current ? { ...current, saved: false } : current)
  }

  async function downloadOriginal() {
    if (!selectedReceipt) return
    setWorking('original')
    setError('')
    try {
      await downloadReceipt(selectedReceipt)
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not download the original document.'))
    } finally {
      setWorking('')
    }
  }

  async function downloadExcel() {
    if (receiptId === null || !result) return
    setWorking('excel')
    setError('')
    try {
      await downloadReceiptExcels([receiptId], includeRawText)
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not generate Excel file.'))
    } finally {
      setWorking('')
    }
  }

  async function downloadPdf() {
    if (receiptId === null || !result) return
    setWorking('pdf')
    setError('')
    try {
      await downloadReceiptPdfs([receiptId], includeRawText)
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not generate PDF report.'))
    } finally {
      setWorking('')
    }
  }

  if (receipts.length === 0) {
    return (
      <section className="panel empty-state">
        Upload a receipt first, then return here to run OCR and verify the extracted fields.
      </section>
    )
  }

  const uncertainCount = fields.filter(field => field.confidence === 'review').length
  const missingCount = fields.filter(field => field.confidence === 'not_found').length
  const verifiedCount = fields.filter(
    field => field.confidence === 'high' || field.confidence === 'manual',
  ).length

  return (
    <div className="receipt-workspace page-enter">
      {error && <div className="app-alert" role="alert">{error}</div>}
      <div className="receipt-review-grid">
        <section className="panel receipt-preview">
          <div className="section-heading">
            <div style={{ minWidth: 0 }}>
              <h2>Original document</h2>
              <p style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {selectedReceipt?.original_filename || 'Select a receipt'}
              </p>
            </div>
            {selectedReceipt && (
              <button
                className="secondary-button"
                type="button"
                onClick={() => void downloadOriginal()}
                disabled={working !== ''}
              >
                <Download size={14} /> Download Original
              </button>
            )}
          </div>

          {selectedReceipt && (
            <div className="doc-meta-strip">
              <span className="doc-meta-chip">
                <FileText size={13} color="#ff6b70" />
                {isPdf ? 'PDF Document' : 'Image Receipt'}
              </span>
              <span className="doc-meta-chip">
                <Calendar size={13} color="#a1a1aa" />
                {new Date(selectedReceipt.upload_date).toLocaleDateString('en-IN')}
              </span>
              <span className="doc-meta-chip">
                Category: <strong style={{ color: '#f5f5f5' }}>{selectedReceipt.category_name || 'Uncategorized'}</strong>
              </span>
            </div>
          )}

          {receipts.length > 1 && (
            <label className="form-field">
              <span>Receipt</span>
              <select
                aria-label="Select receipt"
                value={receiptId ?? ''}
                onChange={event => {
                  const nextId = Number(event.target.value)
                  setSelectedReceiptId(nextId)
                  setPreviewUrl(null)
                  setResult(null)
                  setFields([])
                  setItems([])
                  setZoom(1)
                  setRotation(0)
                  setError('')
                  setNotice('')
                  onReceiptSelected(nextId)
                }}
              >
                {receipts.map(receipt => (
                  <option key={receipt.id} value={receipt.id}>
                    {receipt.original_filename}
                    {receipt.category_name ? ` (${receipt.category_name})` : ''}
                  </option>
                ))}
              </select>
            </label>
          )}

          {!isPdf && previewUrl && (
            <div className="preview-controls-bar">
              <div className="row-actions">
                <button
                  type="button"
                  className="secondary-button"
                  aria-label="Zoom out"
                  onClick={() => setZoom(value => Math.max(0.5, Number((value - 0.25).toFixed(2))))}
                >
                  <ZoomOut size={13} />
                </button>
                <span className="tabular-nums">{Math.round(zoom * 100)}%</span>
                <button
                  type="button"
                  className="secondary-button"
                  aria-label="Zoom in"
                  onClick={() => setZoom(value => Math.min(2.5, Number((value + 0.25).toFixed(2))))}
                >
                  <ZoomIn size={13} />
                </button>
              </div>
              <div className="row-actions">
                <button
                  type="button"
                  className="secondary-button"
                  onClick={() => setRotation(value => (value + 90) % 360)}
                >
                  <RotateCw size={13} /> Rotate
                </button>
                {(zoom !== 1 || rotation !== 0) && (
                  <button
                    type="button"
                    className="text-button"
                    onClick={() => {
                      setZoom(1)
                      setRotation(0)
                    }}
                  >
                    Reset
                  </button>
                )}
              </div>
            </div>
          )}

          <div className="preview-viewport">
            {previewUrl && isPdf ? (
              <iframe src={previewUrl} title="Receipt preview" />
            ) : previewUrl ? (
              <img
                src={previewUrl}
                alt={`Preview of ${selectedReceipt?.original_filename || 'receipt'}`}
                style={{ transform: `scale(${zoom}) rotate(${rotation}deg)` }}
              />
            ) : (
              <div className="empty-state">Preview unavailable for this receipt.</div>
            )}
          </div>
        </section>

        <section className="panel extraction-panel">
          <div className="section-heading">
            <div>
              <h2>OCR review</h2>
              <p>Review every suggested value before saving.</p>
            </div>
            <span className={`status-badge ${result?.saved ? 'verified' : 'pending'}`}>
              {result?.saved ? <CheckCircle2 size={12} /> : null}
              {result?.saved ? 'Saved' : 'Needs review'}
            </span>
          </div>

          <div className="review-controls-bar">
            <label className="form-field">
              <span>OCR language</span>
              <select
                value={language}
                onChange={event => setLanguage(event.target.value as OcrLanguage)}
              >
                <option value="eng+kan">English + Kannada</option>
                <option value="eng">English</option>
                <option value="kan">Kannada</option>
              </select>
            </label>
            <button
              className="primary-button"
              type="button"
              disabled={working !== '' || receiptId === null}
              onClick={() => void runOcr()}
            >
              {working === 'ocr' ? 'Running OCR...' : result ? 'Run OCR / re-extract' : 'Run OCR'}
            </button>
          </div>

          {notice && <p className="notice" role="status">{notice}</p>}

          {result && (
            <>
              <div className="review-status-summary">
                <span className="status-badge verified"><CheckCircle2 size={12} /> {verifiedCount} Verified / High</span>
                {uncertainCount > 0 && <span className="status-badge pending">{uncertainCount} Needs review</span>}
                {missingCount > 0 && <span className="status-badge failed">{missingCount} Missing</span>}
                {result.engine && <span className="period-tag">Engine: {result.engine}</span>}
              </div>

              {result.warnings.map((warning, index) => (
                <p className="review-warning" role="status" key={`${warning}-${index}`}>{warning}</p>
              ))}
              {result.message && <p className="notice">{result.message}</p>}

              {fields.length > 0 ? (
                <div>
                  {EXTRACTION_SECTIONS.map(section => {
                    const sectionFields = fields.filter(field => {
                      const resolved =
                        field.section && VALID_SECTIONS.has(field.section)
                          ? field.section
                          : inferFieldSection(field.key, field.label)
                      return resolved === section.id
                    })
                    if (sectionFields.length === 0) return null
                    return (
                      <div className="review-section-block" key={section.id}>
                        <h3 className="review-section-title">{section.title}</h3>
                        <div className="table-wrapper">
                          <table className="review-fields-table">
                            <thead>
                              <tr><th>Field</th><th>Extracted Value</th><th>Status</th></tr>
                            </thead>
                            <tbody>
                              {sectionFields.map(field => {
                                const isDateField = ['date', 'receipt_date', 'transaction_date'].includes(field.key)
                                const dateInputValue = isDateField ? toDateInputValue(field.value) : ''
                                const useDateInput = isDateField && (!field.value || Boolean(dateInputValue))
                                const confidenceLabel = field.confidence === 'high'
                                  ? 'High'
                                  : field.confidence === 'review'
                                    ? 'Review'
                                    : field.confidence === 'manual'
                                      ? 'Manual'
                                      : 'Not Found'
                                const isUncertain = field.confidence === 'review' || field.confidence === 'not_found'
                                return (
                                  <tr key={field.key} className={isUncertain ? 'uncertain-field' : undefined}>
                                    <td>{field.label}</td>
                                    <td>
                                      <input
                                        type={useDateInput ? 'date' : 'text'}
                                        value={useDateInput ? dateInputValue : field.value ?? ''}
                                        placeholder={`Enter ${field.label.toLowerCase()}`}
                                        onChange={event => updateFieldValue(field.key, event.target.value)}
                                      />
                                    </td>
                                    <td>
                                      <span className={`confidence-label confidence-${field.confidence}`}>
                                        {confidenceLabel}
                                      </span>
                                    </td>
                                  </tr>
                                )
                              })}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )
                  })}
                </div>
              ) : (
                <div className="empty-state">No structured fields were extracted for this receipt.</div>
              )}

              <div className="section-heading line-item-heading">
                <div>
                  <h3>Products / line items</h3>
                  <p>Each detected row is editable; confirm OCR suggestions.</p>
                </div>
                <button className="secondary-button" type="button" onClick={addItem}>
                  + Add item
                </button>
              </div>
              <div className="table-wrapper">
                <table className="line-items-table">
                  <thead>
                    <tr><th>Description</th><th>Category</th><th>Qty</th><th>Unit price</th><th>Total</th><th>Action</th></tr>
                  </thead>
                  <tbody>
                    {items.map((item, index) => (
                      <tr key={`${index}-${item.description}`}>
                        <td><input aria-label={`Item ${index + 1} description`} value={item.description} onChange={event => updateItem(index, { description: event.target.value })} /></td>
                        <td><input aria-label={`Item ${index + 1} category`} value={item.category ?? ''} onChange={event => updateItem(index, { category: event.target.value || null })} /></td>
                        <td><input aria-label={`Item ${index + 1} quantity`} value={item.quantity ?? ''} onChange={event => updateItem(index, { quantity: event.target.value || null })} /></td>
                        <td><input aria-label={`Item ${index + 1} unit price`} value={item.unit_price ?? ''} onChange={event => updateItem(index, { unit_price: event.target.value || null })} /></td>
                        <td><input aria-label={`Item ${index + 1} total`} value={item.total ?? ''} onChange={event => updateItem(index, { total: event.target.value || null })} /></td>
                        <td>
                          <button className="text-button danger-text" type="button" onClick={() => removeItem(index)}>
                            Remove
                          </button>
                        </td>
                      </tr>
                    ))}
                    {items.length === 0 && (
                      <tr><td colSpan={6} className="empty-state">No line items detected. Add rows when needed.</td></tr>
                    )}
                  </tbody>
                </table>
              </div>

              {result.extracted_text && (
                <details className="raw-ocr">
                  <summary>Complete raw OCR text</summary>
                  <pre>{result.extracted_text}</pre>
                </details>
              )}

              <div className="review-save-actions">
                <label>
                  <input
                    type="checkbox"
                    checked={includeRawText}
                    onChange={event => setIncludeRawText(event.target.checked)}
                  />
                  Include raw text in export
                </label>
                <div>
                  <button className="secondary-button" type="button" onClick={() => void downloadExcel()} disabled={working !== ''}>
                    <FileSpreadsheet size={14} /> {working === 'excel' ? 'Generating Excel...' : 'Download Excel'}
                  </button>
                  <button className="secondary-button" type="button" onClick={() => void downloadPdf()} disabled={working !== ''}>
                    <FileText size={14} /> {working === 'pdf' ? 'Generating PDF...' : 'Download PDF'}
                  </button>
                  <button className="primary-button" type="button" onClick={() => void saveCorrections()} disabled={working !== ''}>
                    <Save size={14} /> {working === 'save' ? 'Saving...' : 'Save corrections'}
                  </button>
                </div>
              </div>
            </>
          )}

          {!result && (
            <div className="empty-state" style={{ marginTop: '20px' }}>
              <ScanSearch size={28} style={{ margin: '0 auto 10px', color: '#ff6b70' }} />
              <div>Run OCR to extract and review this receipt.</div>
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
