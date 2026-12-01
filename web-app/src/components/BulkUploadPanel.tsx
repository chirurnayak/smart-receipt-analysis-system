import { useEffect, useRef, useState, type DragEvent } from 'react'
import {
  assignReceiptCategory,
  downloadConsolidatedPdf,
  getErrorMessage,
  listExtractionTemplates,
  saveReceiptExtraction,
  scanReceipt,
  uploadReceipt,
  uploadReceiptsBulk,
  type ExtractedField,
  type ExtractionTemplate,
  type OcrEngine,
  type OcrResult,
  type ReceiptCategory,
  type ReceiptLineItem,
} from '../services/backend'

type UploadStatus = 'pending' | 'processing' | 'completed' | 'failed'

interface QueueItem {
  id: string
  file: File
  previewUrl: string | null
  status: UploadStatus
  progress: number
  error: string
  receiptId: number | null
  engine: string | null
  categoryId: number | null
  result: OcrResult | null
  fields: ExtractedField[]
  items: ReceiptLineItem[]
  dirty: boolean
  saving: boolean
  savedMessage: string
  expanded: boolean
}

interface BulkUploadPanelProps {
  categories?: ReceiptCategory[]
  onProcessed: () => void
  onReviewReceipt: (receiptId: number) => void
}

const MAX_FILE_SIZE = 10 * 1024 * 1024
const ACCEPTED_EXTENSIONS = /\.(jpe?g|png|webp|pdf)$/i

const EXTRACTION_SECTIONS = [
  { key: 'merchant_information', title: 'A. Merchant Information' },
  { key: 'transaction_information', title: 'B. Transaction Information' },
  { key: 'financial_summary', title: 'C. Financial Summary' },
  { key: 'additional_information', title: 'D. Additional Information' },
  { key: 'other_extracted_information', title: 'E. Other Extracted Information' },
] as const

const EMPTY_ITEM: ReceiptLineItem = {
  description: '',
  category: null,
  quantity: null,
  unit_price: null,
  total: null,
  confidence: 'manual',
}

function inferFieldSection(key: string, label: string): string {
  const combined = `${key} ${label}`.toLowerCase()
  if (/merchant|shop|store|vendor|address|phone|tel|gstin|email|contact/.test(combined)) return 'merchant_information'
  if (/subtotal|discount|tax|gst|charge|total|cash|change|balance|amount/.test(combined)) return 'financial_summary'
  if (/receipt|invoice|bill|date|time|payment|method|txn|transaction|ref|approval|payer|customer/.test(combined)) return 'transaction_information'
  if (/note|term|condition|remark|policy|thank/.test(combined)) return 'additional_information'
  return 'other_extracted_information'
}

function findFieldValue(fields: ExtractedField[], ...keys: string[]): string {
  const lookup = new Set(keys.map(k => k.toLowerCase()))
  const match = fields.find(field => lookup.has(field.key.toLowerCase()) && field.value)
  return match?.value?.trim() || ''
}

function BulkUploadPanel({ categories = [], onProcessed, onReviewReceipt }: BulkUploadPanelProps) {
  const [queue, setQueue] = useState<QueueItem[]>([])
  const [templates, setTemplates] = useState<ExtractionTemplate[]>([])
  const [templateId, setTemplateId] = useState('')
  const [engine, setEngine] = useState<OcrEngine>('gemini')
  const [consent, setConsent] = useState(false)
  const [processing, setProcessing] = useState(false)
  const [exportingPdf, setExportingPdf] = useState(false)
  const [batchTitle, setBatchTitle] = useState('')
  const [includeRawText, setIncludeRawText] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [error, setError] = useState('')
  const fileInput = useRef<HTMLInputElement>(null)
  const cameraInput = useRef<HTMLInputElement>(null)
  const queueRef = useRef<QueueItem[]>([])

  useEffect(() => {
    let active = true
    listExtractionTemplates()
      .then(data => {
        if (!active) return
        setTemplates(data)
        if (data.length) setTemplateId(String(data[0].id))
      })
      .catch(requestError => {
        if (active) setError(getErrorMessage(requestError, 'Could not load extraction templates.'))
      })
    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    queueRef.current = queue
  }, [queue])

  useEffect(() => () => {
    queueRef.current.forEach(item => {
      if (item.previewUrl) URL.revokeObjectURL(item.previewUrl)
    })
  }, [])

  function addFiles(files: FileList | File[]) {
    const candidates = Array.from(files)
    const accepted: QueueItem[] = []
    const rejected: string[] = []
    for (const file of candidates) {
      if (!ACCEPTED_EXTENSIONS.test(file.name)) {
        rejected.push(`${file.name}: unsupported format`)
        continue
      }
      if (file.size === 0 || file.size > MAX_FILE_SIZE) {
        rejected.push(`${file.name}: file must be between 1 byte and 10 MB`)
        continue
      }
      accepted.push({
        id: `${file.name}:${file.size}:${file.lastModified}`,
        file,
        previewUrl: URL.createObjectURL(file),
        status: 'pending',
        progress: 0,
        error: '',
        receiptId: null,
        engine: null,
        categoryId: null,
        result: null,
        fields: [],
        items: [],
        dirty: false,
        saving: false,
        savedMessage: '',
        expanded: false,
      })
    }
    setQueue(current => {
      const existing = new Set(current.map(item => item.id))
      const unique = accepted.filter(item => {
        if (existing.has(item.id)) {
          if (item.previewUrl) URL.revokeObjectURL(item.previewUrl)
          return false
        }
        existing.add(item.id)
        return true
      })
      return [...current, ...unique]
    })
    setError(rejected.length ? rejected.join('. ') : '')
  }

  function removeFile(id: string) {
    setQueue(current => {
      const item = current.find(candidate => candidate.id === id)
      if (item?.previewUrl) URL.revokeObjectURL(item.previewUrl)
      return current.filter(candidate => candidate.id !== id)
    })
  }

  function handleDrop(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault()
    setDragging(false)
    addFiles(event.dataTransfer.files)
  }

  async function processQueue(selectedItems = queue.filter(item => item.status === 'pending' || item.status === 'failed')) {
    if (!selectedItems.length || processing) return
    if (engine === 'gemini' && !consent) {
      setError('Consent is required before receipt documents can be sent to Google Gemini.')
      return
    }
    setProcessing(true)
    setError('')

    const receiptIdsByItemId = new Map<string, number>()
    for (const item of selectedItems) {
      if (item.receiptId !== null) {
        receiptIdsByItemId.set(item.id, item.receiptId)
      }
    }

    const itemsNeedingUpload = selectedItems.filter(item => item.receiptId === null)
    if (itemsNeedingUpload.length > 0) {
      const uploadIds = new Set(itemsNeedingUpload.map(item => item.id))
      setQueue(current => current.map(row => (uploadIds.has(row.id)
        ? { ...row, status: 'processing', progress: 8, error: '' }
        : row)))

      if (itemsNeedingUpload.length > 1) {
        try {
          const uploaded = await uploadReceiptsBulk(
            itemsNeedingUpload.map(item => item.file),
            percentage => {
              setQueue(current => current.map(row => (uploadIds.has(row.id)
                ? { ...row, progress: Math.max(row.progress, 8 + percentage) }
                : row)))
            },
          )
          itemsNeedingUpload.forEach((item, idx) => {
            const receipt = uploaded[idx]
            if (receipt) receiptIdsByItemId.set(item.id, receipt.id)
          })
          setQueue(current => current.map(row => {
            const uploadedId = receiptIdsByItemId.get(row.id)
            return uploadedId !== undefined
              ? { ...row, receiptId: uploadedId, progress: Math.max(row.progress, 40) }
              : row
          }))
          onProcessed()
        } catch {
          // Fall back to per-file upload so one bad file does not block the batch.
        }
      }
    }

    let nextIndex = 0
    const worker = async () => {
      while (nextIndex < selectedItems.length) {
        const item = selectedItems[nextIndex]
        nextIndex += 1
        setQueue(current => current.map(row => row.id === item.id
          ? { ...row, status: 'processing', progress: Math.max(row.progress, 15), error: '', savedMessage: '' }
          : row))
        try {
          let receiptId = receiptIdsByItemId.get(item.id) ?? item.receiptId
          if (receiptId === null) {
            const receipt = await uploadReceipt(item.file, percentage => {
              setQueue(current => current.map(row => row.id === item.id
                ? { ...row, progress: Math.max(row.progress, 15 + percentage) }
                : row))
            })
            receiptId = receipt.id
            receiptIdsByItemId.set(item.id, receiptId)
            setQueue(current => current.map(row => row.id === item.id
              ? { ...row, receiptId, progress: Math.max(row.progress, 45) }
              : row))
            onProcessed()
          }
          const result = await scanReceipt(
            receiptId,
            engine,
            'eng+kan',
            templateId ? Number(templateId) : undefined,
            engine === 'gemini' && consent,
          )
          if (result.processing_status !== 'processed') {
            setQueue(current => current.map(row => row.id === item.id
              ? {
                ...row,
                status: 'failed',
                progress: 100,
                engine: result.engine,
                result,
                fields: result.fields,
                items: result.items,
                dirty: false,
                error: result.message || 'No usable receipt data was extracted.',
              }
              : row))
            continue
          }
          setQueue(current => current.map(row => row.id === item.id
            ? {
              ...row,
              status: 'completed',
              progress: 100,
              engine: result.engine,
              result,
              fields: result.fields,
              items: result.items,
              dirty: false,
              error: '',
            }
            : row))
        } catch (requestError) {
          setQueue(current => current.map(row => row.id === item.id
            ? {
              ...row,
              status: 'failed',
              progress: 100,
              error: getErrorMessage(requestError, 'Upload or OCR processing failed.'),
            }
            : row))
        }
      }
    }
    await Promise.all(Array.from({ length: Math.min(2, selectedItems.length) }, worker))
    setProcessing(false)
    onProcessed()
  }

  function toggleExpanded(id: string) {
    setQueue(current => current.map(row => row.id === id ? { ...row, expanded: !row.expanded } : row))
  }

  function updateQueueField(itemId: string, fieldIndex: number, value: string) {
    setQueue(current => current.map(row => {
      if (row.id !== itemId) return row
      const nextFields = row.fields.map((field, idx) => (
        idx === fieldIndex
          ? { ...field, value, confidence: 'manual' as const }
          : field
      ))
      return { ...row, fields: nextFields, dirty: true, savedMessage: '' }
    }))
  }

  function addCustomField(itemId: string, sectionKey: string) {
    const label = window.prompt('Enter field name (e.g. "Store GSTIN", "Customer Name"):')
    if (!label || !label.trim()) return
    const cleanLabel = label.trim()
    const key = cleanLabel.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '') || `custom_${Date.now()}`
    setQueue(current => current.map(row => {
      if (row.id !== itemId) return row
      const uniqueKey = row.fields.some(f => f.key === key) ? `${key}_${row.fields.length + 1}` : key
      return {
        ...row,
        fields: [
          ...row.fields,
          { key: uniqueKey, label: cleanLabel, section: sectionKey, value: '', confidence: 'manual' },
        ],
        dirty: true,
        savedMessage: '',
      }
    }))
  }

  function updateQueueItemRow(itemId: string, rowIndex: number, patch: Partial<ReceiptLineItem>) {
    setQueue(current => current.map(row => {
      if (row.id !== itemId) return row
      const nextItems = row.items.map((line, idx) => (
        idx === rowIndex
          ? { ...line, ...patch, confidence: 'manual' as const }
          : line
      ))
      return { ...row, items: nextItems, dirty: true, savedMessage: '' }
    }))
  }

  function addQueueItemRow(itemId: string) {
    setQueue(current => current.map(row => (
      row.id === itemId
        ? { ...row, items: [...row.items, { ...EMPTY_ITEM }], dirty: true, savedMessage: '' }
        : row
    )))
  }

  function removeQueueItemRow(itemId: string, rowIndex: number) {
    setQueue(current => current.map(row => (
      row.id === itemId
        ? { ...row, items: row.items.filter((_, idx) => idx !== rowIndex), dirty: true, savedMessage: '' }
        : row
    )))
  }

  async function handleCategoryChange(item: QueueItem, rawCategoryId: string) {
    if (item.receiptId === null) return
    const nextCategoryId = rawCategoryId ? Number(rawCategoryId) : null
    try {
      await assignReceiptCategory(item.receiptId, nextCategoryId)
      setQueue(current => current.map(row => (
        row.id === item.id ? { ...row, categoryId: nextCategoryId } : row
      )))
      onProcessed()
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not assign receipt category.'))
    }
  }

  async function saveItemExtraction(item: QueueItem): Promise<boolean> {
    if (item.receiptId === null) return false
    setQueue(current => current.map(row => (
      row.id === item.id ? { ...row, saving: true, savedMessage: '' } : row
    )))
    try {
      const saved = await saveReceiptExtraction(item.receiptId, {
        fields: item.fields,
        items: item.items,
        template_id: item.result?.template_id ?? (templateId ? Number(templateId) : null),
      })
      setQueue(current => current.map(row => (
        row.id === item.id
          ? {
            ...row,
            saving: false,
            dirty: false,
            result: saved,
            fields: saved.fields,
            items: saved.items,
            savedMessage: 'Saved',
          }
          : row
      )))
      onProcessed()
      return true
    } catch (requestError) {
      setQueue(current => current.map(row => (
        row.id === item.id
          ? { ...row, saving: false, error: getErrorMessage(requestError, 'Could not save extraction edits.') }
          : row
      )))
      return false
    }
  }

  async function handleExportConsolidatedPdf() {
    const uploadedItems = queue.filter(item => item.receiptId !== null)
    if (!uploadedItems.length || exportingPdf) return
    setExportingPdf(true)
    setError('')
    try {
      for (const item of uploadedItems) {
        if (item.dirty) {
          const ok = await saveItemExtraction(item)
          if (!ok) {
            setExportingPdf(false)
            return
          }
        }
      }
      const receiptIds = uploadedItems.map(item => item.receiptId as number)
      await downloadConsolidatedPdf(receiptIds, batchTitle.trim() || null, includeRawText)
    } catch (exportError) {
      setError(getErrorMessage(exportError, 'Could not generate consolidated PDF report.'))
    } finally {
      setExportingPdf(false)
    }
  }

  const completed = queue.filter(item => item.status === 'completed').length
  const failed = queue.filter(item => item.status === 'failed').length
  const uploadedCount = queue.filter(item => item.receiptId !== null).length
  const overallProgress = queue.length
    ? Math.round(queue.reduce((total, item) => total + item.progress, 0) / queue.length)
    : 0

  return (
    <section className="panel bulk-upload-panel">
      <div className="section-heading">
        <div>
          <h2>Upload Receipts</h2>
          <p>Choose multiple images or PDFs. Each document is uploaded, processed independently, and can be edited before exporting a consolidated PDF.</p>
        </div>
      </div>

      <label
        className={`upload-zone ${dragging ? 'upload-zone-dragging' : ''}`}
        onDragOver={event => {
          event.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
      >
        <input
          ref={fileInput}
          type="file"
          accept=".jpg,.jpeg,.png,.webp,.pdf"
          multiple
          onChange={event => {
            if (event.target.files) addFiles(event.target.files)
            event.target.value = ''
          }}
        />
        <div className="upload-symbol">↑</div>
        <h3>Drag and drop receipts here</h3>
        <p>Or select multiple files from your device</p>
        <span>Supported formats: JPG, JPEG, PNG, WEBP, PDF (max 10 MB each)</span>
      </label>

      <div className="bulk-source-actions">
        <button className="secondary-button" type="button" onClick={() => fileInput.current?.click()}>
          Browse files
        </button>
        <button className="secondary-button" type="button" onClick={() => cameraInput.current?.click()}>
          Camera
        </button>
        <input
          ref={cameraInput}
          className="visually-hidden"
          type="file"
          accept="image/*"
          capture="environment"
          multiple
          onChange={event => {
            if (event.target.files) addFiles(event.target.files)
            event.target.value = ''
          }}
          aria-label="Capture receipt with camera"
        />
        <label className="engine-choice">
          OCR engine
          <select value={engine} onChange={event => setEngine(event.target.value as OcrEngine)}>
            <option value="gemini">Gemini (cloud, with consent)</option>
            <option value="tesseract">Tesseract (local)</option>
            <option value="paddle">PaddleOCR (local)</option>
          </select>
        </label>
        <label className="engine-choice">
          Extraction template
          <select value={templateId} onChange={event => setTemplateId(event.target.value)}>
            {templates.map(template => (
              <option key={template.id} value={template.id}>{template.name}</option>
            ))}
          </select>
        </label>
      </div>
      <p className="notice">
        Camera access depends on your mobile browser and device permissions. If capture is unavailable or denied, use Browse files.
      </p>

      {engine === 'gemini' && (
        <label className="cloud-consent">
          <input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} />
          I consent to sending these selected receipts to Google Gemini for OCR and extraction.
        </label>
      )}
      {error && <div className="app-alert" role="alert">{error}</div>}

      {queue.length > 0 && (
        <>
          <div className="batch-progress">
            <span>{overallProgress}% overall · {completed} successful · {failed} failed · {queue.length - completed - failed} pending</span>
            <progress value={overallProgress} max="100">{overallProgress}%</progress>
          </div>
          <ul className="upload-queue">
            {queue.map(item => {
              const merchant = findFieldValue(item.fields, 'merchant_name', 'payer_name')
              const total = findFieldValue(item.fields, 'total_amount', 'grand_total', 'amount')
              const receiptDate = findFieldValue(item.fields, 'date', 'transaction_date')
              return (
                <li key={item.id} className="upload-queue-card">
                  <div className="upload-queue-item">
                    {item.previewUrl && item.file.name.toLowerCase().endsWith('.pdf')
                      ? <object className="pdf-preview" data={item.previewUrl} type="application/pdf" aria-label={`Preview of ${item.file.name}`}>PDF</object>
                      : item.previewUrl
                        ? <img src={item.previewUrl} alt={`Preview of ${item.file.name}`} />
                        : <div className="file-preview-icon">{item.file.name.toLowerCase().endsWith('.pdf') ? 'PDF' : 'FILE'}</div>}
                    <div className="upload-file-details">
                      <strong title={item.file.name}>{item.file.name}</strong>
                      <span>
                        {(item.file.size / 1024).toFixed(1)} KB · {item.status}
                        {item.engine ? ` · ${item.engine}` : ''}
                        {merchant ? ` · ${merchant}` : ''}
                        {receiptDate ? ` · ${receiptDate}` : ''}
                        {total ? ` · Total: ${total}` : ''}
                        {item.items.length ? ` · ${item.items.length} item(s)` : ''}
                      </span>
                      <progress value={item.progress} max="100">{item.progress}%</progress>
                      {item.error && <small className="danger-text">{item.error}</small>}
                      {item.savedMessage && <small className="saved-text">{item.savedMessage}</small>}
                    </div>
                    {item.receiptId !== null && (
                      <select
                        aria-label={`Category for ${item.file.name}`}
                        value={item.categoryId ?? ''}
                        onChange={event => void handleCategoryChange(item, event.target.value)}
                      >
                        <option value="">Uncategorized</option>
                        {categories.map(category => (
                          <option key={category.id} value={category.id}>{category.name}</option>
                        ))}
                      </select>
                    )}
                    {(item.status === 'completed' || (item.result && item.fields.length > 0)) && (
                      <button className="text-button" type="button" onClick={() => toggleExpanded(item.id)}>
                        {item.expanded ? 'Hide Fields' : 'Edit Fields'}
                      </button>
                    )}
                    {item.status === 'completed' && item.receiptId !== null && (
                      <button className="text-button" type="button" onClick={() => onReviewReceipt(item.receiptId!)}>
                        Full Review
                      </button>
                    )}
                    {item.status === 'failed' && (
                      <button className="text-button" type="button" disabled={processing} onClick={() => void processQueue([item])}>
                        Retry
                      </button>
                    )}
                    {item.status !== 'processing' && (
                      <button className="text-button danger-text" type="button" onClick={() => removeFile(item.id)}>
                        Remove
                      </button>
                    )}
                  </div>

                  {item.expanded && (
                    <div className="batch-inline-editor">
                      {item.result?.warnings && item.result.warnings.length > 0 && (
                        <div className="notice">{item.result.warnings.join(' ')}</div>
                      )}
                      {EXTRACTION_SECTIONS.map(section => {
                        const indexedFields = item.fields
                          .map((field, index) => ({ field, index }))
                          .filter(({ field }) => (field.section || inferFieldSection(field.key, field.label)) === section.key)
                        return (
                          <div key={section.key} className="extraction-section">
                            <div className="section-heading">
                              <h4>{section.title}</h4>
                              <button className="text-button" type="button" onClick={() => addCustomField(item.id, section.key)}>
                                + Add field
                              </button>
                            </div>
                            {indexedFields.length > 0 && (
                              <div className="review-fields">
                                {indexedFields.map(({ field, index }) => (
                                  <label key={`${field.key}-${index}`} className={`form-field ${field.confidence === 'review' ? 'uncertain-field' : ''}`}>
                                    <span>{field.label}</span>
                                    <input
                                      type="text"
                                      value={field.value ?? ''}
                                      placeholder={field.confidence === 'not_found' ? 'Not found' : ''}
                                      onChange={event => updateQueueField(item.id, index, event.target.value)}
                                    />
                                  </label>
                                ))}
                              </div>
                            )}
                          </div>
                        )
                      })}

                      <div className="extraction-section">
                        <div className="section-heading">
                          <h4>Product / Item Details</h4>
                          <button className="text-button" type="button" onClick={() => addQueueItemRow(item.id)}>
                            + Add item
                          </button>
                        </div>
                        <div className="table-wrapper">
                          <table className="line-items-table">
                            <thead>
                              <tr>
                                <th>Description</th>
                                <th>Category</th>
                                <th>Qty</th>
                                <th>Unit price</th>
                                <th>Total</th>
                                <th>Action</th>
                              </tr>
                            </thead>
                            <tbody>
                              {item.items.map((line, idx) => (
                                <tr key={idx}>
                                  <td>
                                    <input
                                      type="text"
                                      value={line.description}
                                      onChange={event => updateQueueItemRow(item.id, idx, { description: event.target.value })}
                                    />
                                  </td>
                                  <td>
                                    <input
                                      type="text"
                                      value={line.category ?? ''}
                                      onChange={event => updateQueueItemRow(item.id, idx, { category: event.target.value || null })}
                                    />
                                  </td>
                                  <td>
                                    <input
                                      type="text"
                                      value={line.quantity ?? ''}
                                      onChange={event => updateQueueItemRow(item.id, idx, { quantity: event.target.value || null })}
                                    />
                                  </td>
                                  <td>
                                    <input
                                      type="text"
                                      value={line.unit_price ?? ''}
                                      onChange={event => updateQueueItemRow(item.id, idx, { unit_price: event.target.value || null })}
                                    />
                                  </td>
                                  <td>
                                    <input
                                      type="text"
                                      value={line.total ?? ''}
                                      onChange={event => updateQueueItemRow(item.id, idx, { total: event.target.value || null })}
                                    />
                                  </td>
                                  <td>
                                    <button className="text-button danger-text" type="button" onClick={() => removeQueueItemRow(item.id, idx)}>
                                      Remove
                                    </button>
                                  </td>
                                </tr>
                              ))}
                              {item.items.length === 0 && (
                                <tr>
                                  <td colSpan={6}>No line items extracted.</td>
                                </tr>
                              )}
                            </tbody>
                          </table>
                        </div>
                      </div>

                      <div className="upload-actions">
                        <button
                          className="primary-button"
                          type="button"
                          disabled={item.saving}
                          onClick={() => void saveItemExtraction(item)}
                        >
                          {item.saving ? 'Saving…' : item.dirty ? 'Save Changes' : 'Saved'}
                        </button>
                      </div>
                    </div>
                  )}
                </li>
              )
            })}
          </ul>

          <div className="upload-actions">
            <button
              className="secondary-button"
              type="button"
              disabled={processing || exportingPdf}
              onClick={() => {
                queue.forEach(item => {
                  if (item.previewUrl) URL.revokeObjectURL(item.previewUrl)
                })
                setQueue([])
              }}
            >
              Clear queue
            </button>
            <button
              className="primary-button"
              type="button"
              disabled={processing || !queue.some(item => item.status === 'pending' || item.status === 'failed')}
              onClick={() => void processQueue()}
            >
              {processing ? 'Processing…' : 'Process All'}
            </button>
          </div>

          {uploadedCount > 0 && (
            <div className="consolidated-export-bar">
              <input
                type="text"
                className="filter-input"
                placeholder="Batch report title (optional)"
                value={batchTitle}
                onChange={event => setBatchTitle(event.target.value)}
              />
              <label className="cloud-consent">
                <input
                  type="checkbox"
                  checked={includeRawText}
                  onChange={event => setIncludeRawText(event.target.checked)}
                />
                Include raw OCR text
              </label>
              <button
                className="primary-button"
                type="button"
                disabled={processing || exportingPdf}
                onClick={() => void handleExportConsolidatedPdf()}
              >
                {exportingPdf ? 'Generating PDF…' : `↓ Consolidated PDF (${uploadedCount})`}
              </button>
            </div>
          )}
        </>
      )}
    </section>
  )
}

export default BulkUploadPanel
