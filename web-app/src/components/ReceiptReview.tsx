import axios from 'axios'
import { useEffect, useMemo, useState } from 'react'
import {
  AlertTriangle,
  Calendar,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Download,
  FileSpreadsheet,
  FileText,
  Plus,
  RefreshCw,
  RotateCw,
  Save,
  ScanSearch,
  SlidersHorizontal,
  Trash2,
  ZoomIn,
  ZoomOut,
} from 'lucide-react'
import {
  createExtractionTemplate,
  deleteExtractionTemplate,
  downloadReceipt,
  downloadReceiptExcels,
  downloadReceiptPdfs,
  getErrorMessage,
  getReceiptExtraction,
  getReceiptPreview,
  listExtractionTemplates,
  saveReceiptExtraction,
  scanReceipt,
  updateExtractionTemplate,
  type ExtractedField,
  type ExtractionFieldDefinition,
  type ExtractionTemplate,
  type OcrLanguage,
  type OcrResult,
  type Receipt,
  type ReceiptLineItem,
} from '../services/backend'

const EXTRACTION_SECTIONS = [
  { key: 'merchant_information', title: 'A. Merchant Information' },
  { key: 'transaction_information', title: 'B. Transaction Information' },
  { key: 'financial_summary', title: 'C. Financial Summary' },
  { key: 'additional_information', title: 'D. Additional Information' },
  { key: 'other_extracted_information', title: 'E. Other Extracted Information' },
] as const

function inferFieldSection(key: string, label: string): string {
  const combined = `${key} ${label}`.toLowerCase()
  if (/merchant|shop|store|vendor|address|phone|tel|gstin|email|contact/.test(combined)) return 'merchant_information'
  if (/subtotal|discount|tax|gst|charge|total|cash|change|balance|amount/.test(combined)) return 'financial_summary'
  if (/receipt|invoice|bill|date|time|payment|method|txn|transaction|ref|approval|payer|customer/.test(combined)) return 'transaction_information'
  if (/note|term|condition|remark|policy|thank/.test(combined)) return 'additional_information'
  return 'other_extracted_information'
}

interface ReceiptReviewProps {
  receipts: Receipt[]
  initialReceiptId: number | null
  onReceiptSelected: (receiptId: number | null) => void
  onSaved: () => void
}

const EMPTY_ITEM: ReceiptLineItem = {
  description: '',
  category: null,
  quantity: null,
  unit_price: null,
  total: null,
  confidence: 'manual',
}

function isNotFound(error: unknown): boolean {
  return axios.isAxiosError(error) && error.response?.status === 404
}

function ReceiptReview({ receipts, initialReceiptId, onReceiptSelected, onSaved }: ReceiptReviewProps) {
  const [receiptId, setReceiptId] = useState<number | null>(initialReceiptId)
  const [templates, setTemplates] = useState<ExtractionTemplate[]>([])
  const [templateId, setTemplateId] = useState<number | null>(null)
  const [templateName, setTemplateName] = useState('')
  const [documentType, setDocumentType] = useState('receipt')
  const [templateFields, setTemplateFields] = useState<ExtractionFieldDefinition[]>([])
  const [showTemplateEditor, setShowTemplateEditor] = useState(false)
  const [fields, setFields] = useState<ExtractedField[]>([])
  const [items, setItems] = useState<ReceiptLineItem[]>([])
  const [result, setResult] = useState<OcrResult | null>(null)
  const [language, setLanguage] = useState<OcrLanguage>('eng+kan')
  const [previewUrl, setPreviewUrl] = useState('')
  const [zoom, setZoom] = useState(1)
  const [rotation, setRotation] = useState(0)
  const [includeRawText, setIncludeRawText] = useState(false)
  const [templateLoading, setTemplateLoading] = useState(false)
  const [working, setWorking] = useState('')
  const [error, setError] = useState('')

  const selectedReceipt = useMemo(
    () => receipts.find(receipt => receipt.id === receiptId) || null,
    [receiptId, receipts],
  )

  const isPdf = Boolean(selectedReceipt?.original_filename.toLowerCase().endsWith('.pdf'))

  useEffect(() => {
    const timeout = window.setTimeout(() => {
      if (initialReceiptId !== null) {
        setReceiptId(initialReceiptId)
      } else if (receiptId === null && receipts.length > 0) {
        setReceiptId(receipts[0].id)
      }
    }, 0)
    return () => window.clearTimeout(timeout)
  }, [initialReceiptId, receiptId, receipts])

  useEffect(() => {
    let active = true
    listExtractionTemplates()
      .then(data => {
        if (!active) return
        setTemplates(data)
        if (data.length > 0) setTemplateId(current => current ?? data[0].id)
      })
      .catch(requestError => {
        if (active) setError(getErrorMessage(requestError, 'Could not load extraction templates.'))
      })
    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    const template = templates.find(item => item.id === templateId)
    if (!template) return
    const timeout = window.setTimeout(() => {
      setTemplateName(template.name)
      setDocumentType(template.document_type)
      setTemplateFields(template.fields.map(field => ({ ...field })))
    }, 0)
    return () => window.clearTimeout(timeout)
  }, [templateId, templates])

  useEffect(() => {
    let active = true
    let objectUrl = ''
    if (receiptId === null) {
      return () => {
        active = false
      }
    }
    getReceiptPreview(receiptId)
      .then(blob => {
        if (!active) return
        objectUrl = URL.createObjectURL(blob)
        setPreviewUrl(objectUrl)
      })
      .catch(requestError => {
        if (active) setError(getErrorMessage(requestError, 'Could not display the original document.'))
      })
    if (selectedReceipt?.processing_status === 'processed') {
      getReceiptExtraction(receiptId)
        .then(data => {
          if (!active) return
          setResult(data)
          setFields(data.fields)
          setItems(data.items)
          if (data.template_id) setTemplateId(data.template_id)
        })
        .catch(requestError => {
          if (active && !isNotFound(requestError)) {
            setError(getErrorMessage(requestError, 'Could not load saved OCR results.'))
          }
        })
    }
    return () => {
      active = false
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [receiptId, selectedReceipt?.processing_status])

  function chooseReceipt(value: string) {
    const nextId = value ? Number(value) : null
    setZoom(1)
    setRotation(0)
    setPreviewUrl('')
    setResult(null)
    setFields([])
    setItems([])
    setReceiptId(nextId)
    onReceiptSelected(nextId)
  }

  function chooseTemplate(value: string) {
    const nextId = Number(value)
    const nextTemplate = templates.find(template => template.id === nextId)
    if (!nextTemplate) return
    const previousValues = new Map(fields.map(field => [field.key, field]))
    setTemplateId(nextId)
    setFields(nextTemplate.fields.filter(field => field.enabled).map(field => {
      const current = previousValues.get(field.key)
      return current || {
        key: field.key,
        label: field.label,
        value: null,
        confidence: 'not_found' as const,
      }
    }))
    setResult(current => current ? { ...current, saved: false, template_id: nextId } : current)
  }

  function updateField(key: string, value: string) {
    setFields(current => current.map(field => field.key === key
      ? { ...field, value: value || null, confidence: value ? 'manual' : 'not_found' }
      : field))
    setResult(current => current ? { ...current, saved: false } : current)
  }

  function updateItem(index: number, key: keyof ReceiptLineItem, value: string) {
    setItems(current => current.map((item, itemIndex) => itemIndex === index
      ? {
          ...item,
          [key]: value || null,
          confidence: 'manual',
        }
      : item))
    setResult(current => current ? { ...current, saved: false } : current)
  }

  async function runOcr() {
    if (receiptId === null || (!selectedReceipt?.category_id && templateId === null)) return
    setWorking('ocr')
    setError('')
    try {
      const data = await scanReceipt(
        receiptId,
        language,
        selectedReceipt?.category_id ? undefined : (templateId ?? undefined),
      )
      setResult(data)
      setFields(data.fields)
      setItems(data.items)
      onSaved()
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'OCR processing failed.'))
    } finally {
      setWorking('')
    }
  }

  async function saveCorrections() {
    if (receiptId === null || templateId === null || !result) return
    setWorking('save')
    setError('')
    try {
      const data = await saveReceiptExtraction(receiptId, {
        fields,
        items,
        template_id: templateId,
      })
      setResult(data)
      setFields(data.fields)
      setItems(data.items)
      onSaved()
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not save your corrections.'))
    } finally {
      setWorking('')
    }
  }

  function addTemplateField() {
    let suffix = templateFields.length + 1
    let key = `custom_field_${suffix}`
    while (templateFields.some(field => field.key === key)) {
      suffix += 1
      key = `custom_field_${suffix}`
    }
    setTemplateFields(current => [...current, {
      key,
      label: `Custom field ${suffix}`,
      data_type: 'text',
      enabled: true,
      description: '',
      synonyms: [],
    }])
  }

  function editTemplateField(index: number, changes: Partial<ExtractionFieldDefinition>) {
    setTemplateFields(current => current.map((field, fieldIndex) =>
      fieldIndex === index ? { ...field, ...changes } : field,
    ))
  }

  async function saveTemplate() {
    if (templateFields.length === 0 || !templateFields.some(field => field.enabled)) {
      setError('Keep at least one extraction field enabled.')
      return
    }
    setTemplateLoading(true)
    setError('')
    try {
      const payload = { name: templateName, document_type: documentType, fields: templateFields }
      const existing = templates.find(template => template.id === templateId)
      const saved = existing
        ? await updateExtractionTemplate(existing.id, payload)
        : await createExtractionTemplate(payload)
      setTemplates(current => existing
        ? current.map(template => template.id === saved.id ? saved : template)
        : [...current, saved])
      setTemplateId(saved.id)
      setTemplateFields(saved.fields)
      setTemplateName(saved.name)
      setDocumentType(saved.document_type)
      const currentValues = new Map(fields.map(field => [field.key, field]))
      const updatedFields = saved.fields.filter(field => field.enabled).map(field => {
        const existingField = currentValues.get(field.key)
        return existingField
          ? { ...existingField, label: field.label }
          : { key: field.key, label: field.label, value: null, confidence: 'not_found' as const }
      })
      if (result) {
        setFields(updatedFields)
        setResult(current => current ? { ...current, fields: updatedFields, template_id: saved.id, saved: false } : current)
      }
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not save this field template.'))
    } finally {
      setTemplateLoading(false)
    }
  }

  async function createTemplate() {
    setTemplateLoading(true)
    setError('')
    try {
      const fieldsToCopy = templateFields.length > 0 ? templateFields : []
      const created = await createExtractionTemplate({
        name: `New template ${templates.length + 1}`,
        document_type: 'receipt',
        fields: fieldsToCopy,
      })
      setTemplates(current => [...current, created])
      setTemplateId(created.id)
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not create a field template.'))
    } finally {
      setTemplateLoading(false)
    }
  }

  async function removeTemplate() {
    if (templateId === null || templates.length <= 1) return
    setTemplateLoading(true)
    setError('')
    try {
      await deleteExtractionTemplate(templateId)
      const remaining = templates.filter(template => template.id !== templateId)
      setTemplates(remaining)
      setTemplateId(remaining[0]?.id ?? null)
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not delete this field template.'))
    } finally {
      setTemplateLoading(false)
    }
  }

  async function downloadPdf() {
    if (receiptId === null || !result) {
      setError('Run OCR and save your extraction before exporting it.')
      return
    }
    setWorking('pdf')
    setError('')
    try {
      await downloadReceiptPdfs([receiptId], includeRawText)
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not export this receipt as PDF.'))
    } finally {
      setWorking('')
    }
  }

  async function downloadExcel() {
    if (receiptId === null || !result) {
      setError('Run OCR and save your extraction before exporting it.')
      return
    }
    setWorking('excel')
    setError('')
    try {
      await downloadReceiptExcels([receiptId], includeRawText)
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not export this receipt as Excel.'))
    } finally {
      setWorking('')
    }
  }

  function addCustomSectionField(sectionKey: string) {
    let suffix = fields.length + 1
    let key = `custom_${sectionKey}_${suffix}`
    while (fields.some(field => field.key === key)) {
      suffix += 1
      key = `custom_${sectionKey}_${suffix}`
    }
    setFields(current => [
      ...current,
      {
        key,
        label: 'Additional field',
        section: sectionKey,
        value: '',
        confidence: 'manual',
      },
    ])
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

  const uncertainCount = fields.filter(f => f.confidence === 'review').length
  const missingCount = fields.filter(f => f.confidence === 'not_found').length
  const highCount = fields.filter(f => f.confidence === 'high' || f.confidence === 'manual').length

  return (
    <div className="receipt-workspace page-enter">
      <section className="panel">
        <div className="section-heading">
          <div>
            <h2>Document &amp; Extraction Template</h2>
            <p>Select a receipt to inspect side-by-side and configure extraction templates.</p>
          </div>
          <button
            className="secondary-button"
            type="button"
            onClick={() => setShowTemplateEditor(v => !v)}
          >
            <SlidersHorizontal size={14} />
            {showTemplateEditor ? 'Hide Template Editor' : 'Customize Fields'}
            {showTemplateEditor ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
          </button>
        </div>

        <div className="receipt-workspace-toolbar" style={{ marginTop: '12px' }}>
          <label className="form-field">
            <span>Document</span>
            <select value={receiptId ?? ''} onChange={event => chooseReceipt(event.target.value)}>
              <option value="">Select a document</option>
              {receipts.map(receipt => (
                <option key={receipt.id} value={receipt.id}>
                  {receipt.original_filename} ({receipt.processing_status})
                </option>
              ))}
            </select>
          </label>
          <label className="form-field">
            <span>Field template</span>
            <select value={templateId ?? ''} onChange={event => chooseTemplate(event.target.value)}>
              {templates.map(template => (
                <option key={template.id} value={template.id}>{template.name} · {template.document_type}</option>
              ))}
            </select>
          </label>
        </div>

        {showTemplateEditor && (
          <div className="template-editor">
            <div className="section-heading">
              <div>
                <h3>Customize extraction fields</h3>
                <p>Enable fields to extract, change their labels, or add your own.</p>
              </div>
            </div>
            <div className="receipt-workspace-toolbar" style={{ marginTop: '10px' }}>
              <label className="form-field">
                <span>Template name</span>
                <input value={templateName} maxLength={100} onChange={event => setTemplateName(event.target.value)} />
              </label>
              <label className="form-field">
                <span>Document type</span>
                <input value={documentType} maxLength={80} onChange={event => setDocumentType(event.target.value)} />
              </label>
            </div>
            <div className="template-fields">
              {templateFields.map((field, index) => (
                <div className="template-field-row" key={field.key}>
                  <label className="template-field-enabled">
                    <input
                      type="checkbox"
                      checked={field.enabled}
                      onChange={event => editTemplateField(index, { enabled: event.target.checked })}
                      aria-label={`Extract ${field.label}`}
                    />
                  </label>
                  <input
                    aria-label={`Field name ${field.label}`}
                    value={field.label}
                    maxLength={100}
                    onChange={event => editTemplateField(index, { label: event.target.value })}
                  />
                  <select
                    aria-label={`Field type ${field.label}`}
                    value={field.data_type}
                    onChange={event => editTemplateField(index, {
                      data_type: event.target.value as ExtractionFieldDefinition['data_type'],
                    })}
                  >
                    <option value="text">Text</option>
                    <option value="number">Number</option>
                    <option value="currency">Currency</option>
                    <option value="date">Date</option>
                  </select>
                  <button
                    className="text-button danger-text"
                    type="button"
                    onClick={() => setTemplateFields(current => current.filter((_, fieldIndex) => fieldIndex !== index))}
                    aria-label={`Delete ${field.label}`}
                  >
                    <Trash2 size={13} /> Remove
                  </button>
                  <div className="template-field-meta">
                    <input
                      aria-label={`Description for ${field.label}`}
                      value={field.description}
                      maxLength={500}
                      placeholder="Field description"
                      onChange={event => editTemplateField(index, { description: event.target.value })}
                    />
                    <input
                      aria-label={`Synonyms for ${field.label}`}
                      value={field.synonyms.join(', ')}
                      placeholder="Synonyms, comma separated"
                      onChange={event => editTemplateField(index, {
                        synonyms: event.target.value.split(',').map(value => value.trim()).filter(Boolean),
                      })}
                    />
                  </div>
                </div>
              ))}
            </div>
            <div className="row-actions template-actions">
              <button className="secondary-button" type="button" onClick={addTemplateField}>
                <Plus size={14} /> Add field
              </button>
              <button className="secondary-button" type="button" onClick={createTemplate} disabled={templateLoading || templateFields.length === 0}>
                New template
              </button>
              <button className="secondary-button danger-text" type="button" onClick={removeTemplate} disabled={templateLoading || templates.length <= 1}>
                Delete template
              </button>
              <button className="primary-button" type="button" onClick={saveTemplate} disabled={templateLoading || !templateName.trim()}>
                <Save size={14} /> {templateLoading ? 'Saving…' : 'Save field preferences'}
              </button>
            </div>
          </div>
        )}
      </section>

      {error && <div className="app-alert" role="alert">{error}</div>}

      {selectedReceipt && (
        <section className="receipt-review-grid">
          {/* LEFT: Original Receipt Preview & Document Info */}
          <div className="panel receipt-preview">
            <div className="section-heading">
              <div style={{ minWidth: 0 }}>
                <h2>Original Receipt Preview</h2>
                <p style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {selectedReceipt.original_filename}
                </p>
              </div>
              <button className="secondary-button" type="button" onClick={downloadOriginal} disabled={working !== ''}>
                <Download size={14} /> Download Original
              </button>
            </div>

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

            {!isPdf && previewUrl && (
              <div className="preview-controls-bar">
                <div className="row-actions">
                  <button
                    type="button"
                    className="secondary-button"
                    style={{ padding: '6px 10px', fontSize: '11.5px' }}
                    onClick={() => setZoom(z => Math.max(0.5, Number((z - 0.25).toFixed(2))))}
                    aria-label="Zoom out"
                  >
                    <ZoomOut size={13} />
                  </button>
                  <span className="tabular-nums" style={{ fontSize: '12px', fontWeight: 600, minWidth: '46px', textAlign: 'center', color: '#f5f5f5' }}>
                    {Math.round(zoom * 100)}%
                  </span>
                  <button
                    type="button"
                    className="secondary-button"
                    style={{ padding: '6px 10px', fontSize: '11.5px' }}
                    onClick={() => setZoom(z => Math.min(2.5, Number((z + 0.25).toFixed(2))))}
                    aria-label="Zoom in"
                  >
                    <ZoomIn size={13} />
                  </button>
                </div>
                <div className="row-actions">
                  <button
                    type="button"
                    className="secondary-button"
                    style={{ padding: '6px 10px', fontSize: '11.5px' }}
                    onClick={() => setRotation(r => (r + 90) % 360)}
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
                <iframe title="Receipt preview" src={previewUrl} />
              ) : previewUrl ? (
                <img
                  src={previewUrl}
                  alt={`Preview of ${selectedReceipt.original_filename}`}
                  style={{
                    transform: `scale(${zoom}) rotate(${rotation}deg)`,
                  }}
                />
              ) : (
                <div className="empty-state">Loading document preview…</div>
              )}
            </div>
          </div>

          {/* RIGHT: Extracted OCR Information */}
          <div className="panel extraction-panel">
            <div className="section-heading">
              <div>
                <h2>Extracted OCR Information</h2>
                <p>Verify merchant, transaction, amount, date, and payment details before saving.</p>
              </div>
              <span className={`status-badge ${result?.saved ? 'verified' : 'pending'}`}>
                <span />{result?.saved ? 'Saved' : 'Needs review'}
              </span>
            </div>

            <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'flex-end', gap: '12px', marginTop: '14px' }}>
              <label className="form-field" style={{ margin: 0, flex: '1 1 200px' }}>
                <span>OCR language</span>
                <select value={language} onChange={event => setLanguage(event.target.value as OcrLanguage)}>
                  <option value="eng+kan">English + Kannada</option>
                  <option value="eng">English</option>
                  <option value="kan">Kannada</option>
                </select>
              </label>
              <button className="primary-button" type="button" onClick={runOcr} disabled={working !== '' || templateId === null}>
                <RefreshCw size={14} /> {working === 'ocr' ? 'Processing…' : result ? 'Re-extract OCR' : 'Run OCR Extraction'}
              </button>
            </div>

            {result && (
              <>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px', marginTop: '14px' }}>
                  <span className="status-badge verified">
                    <CheckCircle2 size={12} /> {highCount} Verified / High
                  </span>
                  {uncertainCount > 0 && (
                    <span className="status-badge pending">
                      <AlertTriangle size={12} /> {uncertainCount} Low Confidence
                    </span>
                  )}
                  {missingCount > 0 && (
                    <span className="status-badge failed">
                      <AlertTriangle size={12} /> {missingCount} Missing
                    </span>
                  )}
                  {result.engine && (
                    <span className="period-tag">Engine: {result.engine}</span>
                  )}
                </div>

                {result.warnings.map((warning, index) => (
                  <p className="review-warning" role="status" key={`${warning}-${index}`}>{warning}</p>
                ))}

                {result.message && <p className="notice">{result.message}</p>}

                {/* Core Key Transaction Highlights (if present in extracted fields) */}
                {(result.payer_name.value || result.amount.value || result.transaction_date.value || result.payment_method.value || result.transaction_id.value) && (
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(145px, 1fr))', gap: '10px', marginTop: '14px' }}>
                    <div style={{ padding: '10px 12px', borderRadius: '10px', background: '#18181b', border: '1px solid rgba(255,255,255,0.07)' }}>
                      <div style={{ fontSize: '10.5px', color: '#a1a1aa' }}>Merchant / Payer</div>
                      <div style={{ fontSize: '13px', fontWeight: 700, color: '#f5f5f5', marginTop: '3px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {result.payer_name.value || '—'}
                      </div>
                    </div>
                    <div style={{ padding: '10px 12px', borderRadius: '10px', background: 'rgba(230, 57, 70, 0.08)', border: '1px solid rgba(230, 57, 70, 0.25)' }}>
                      <div style={{ fontSize: '10.5px', color: '#ff6b70' }}>Amount</div>
                      <div className="tabular-nums" style={{ fontSize: '14px', fontWeight: 800, color: '#ffffff', marginTop: '3px' }}>
                        {result.amount.value || '—'}
                      </div>
                    </div>
                    <div style={{ padding: '10px 12px', borderRadius: '10px', background: '#18181b', border: '1px solid rgba(255,255,255,0.07)' }}>
                      <div style={{ fontSize: '10.5px', color: '#a1a1aa' }}>Date</div>
                      <div className="tabular-nums" style={{ fontSize: '13px', fontWeight: 700, color: '#f5f5f5', marginTop: '3px' }}>
                        {result.transaction_date.value || '—'}
                      </div>
                    </div>
                    <div style={{ padding: '10px 12px', borderRadius: '10px', background: '#18181b', border: '1px solid rgba(255,255,255,0.07)' }}>
                      <div style={{ fontSize: '10.5px', color: '#a1a1aa' }}>Payment / Txn ID</div>
                      <div style={{ fontSize: '12.5px', fontWeight: 600, color: '#f5f5f5', marginTop: '3px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {[result.payment_method.value, result.transaction_id.value].filter(Boolean).join(' · ') || '—'}
                      </div>
                    </div>
                  </div>
                )}

                {EXTRACTION_SECTIONS.map(section => {
                  const sectionFields = fields.filter(
                    field => (field.section || inferFieldSection(field.key, field.label)) === section.key,
                  )
                  if (sectionFields.length === 0 && section.key !== 'other_extracted_information') {
                    return null
                  }
                  return (
                    <div className="extraction-section" key={section.key}>
                      <div className="section-heading">
                        <h3>{section.title}</h3>
                        <button
                          className="text-button"
                          type="button"
                          onClick={() => addCustomSectionField(section.key)}
                        >
                          <Plus size={13} /> Add field
                        </button>
                      </div>
                      <div className="review-fields">
                        {sectionFields.map(field => {
                          const isMultiline = (field.value || '').includes('\n') ||
                            /address|note|term|other_extracted_information/.test(field.key)
                          const fieldStateClass = field.confidence === 'review'
                            ? 'uncertain-field'
                            : field.confidence === 'not_found'
                              ? 'missing-field'
                              : ''
                          return (
                            <label
                              className={`form-field ${fieldStateClass}`}
                              key={field.key}
                            >
                              <span>
                                {field.label}
                                <small className={`confidence-label confidence-${field.confidence}`}>
                                  {field.confidence === 'review' ? 'uncertain' : field.confidence.replace('_', ' ')}
                                </small>
                              </span>
                              {isMultiline ? (
                                <textarea
                                  rows={3}
                                  value={field.value || ''}
                                  placeholder={field.confidence === 'not_found' ? 'Missing — enter manually' : ''}
                                  onChange={event => updateField(field.key, event.target.value)}
                                />
                              ) : (
                                <input
                                  value={field.value || ''}
                                  type={field.key === 'date' ? 'date' : 'text'}
                                  placeholder={field.confidence === 'not_found' ? 'Missing — enter manually' : ''}
                                  onChange={event => updateField(field.key, event.target.value)}
                                />
                              )}
                            </label>
                          )
                        })}
                        {sectionFields.length === 0 && (
                          <p className="notice" style={{ gridColumn: '1 / -1' }}>No unclassified text. Use &ldquo;Add field&rdquo; to add notes or extra details.</p>
                        )}
                      </div>
                    </div>
                  )
                })}

                <div className="section-heading line-item-heading">
                  <div>
                    <h3>Products / line items</h3>
                    <p>Each detected row is editable; confirm OCR suggestions.</p>
                  </div>
                  <button className="secondary-button" type="button" onClick={() => {
                    setItems(current => [...current, { ...EMPTY_ITEM }])
                    setResult(current => current ? { ...current, saved: false } : current)
                  }}>
                    <Plus size={14} /> Add item
                  </button>
                </div>
                <div className="table-wrapper">
                  <table className="line-items-table">
                    <thead>
                      <tr><th>DESCRIPTION</th><th>CATEGORY</th><th>QTY</th><th>UNIT PRICE</th><th>TOTAL</th><th>ACTION</th></tr>
                    </thead>
                    <tbody>
                      {items.map((item, index) => (
                        <tr key={`${index}-${item.description}`}>
                          <td><input aria-label={`Item ${index + 1} description`} value={item.description} onChange={event => updateItem(index, 'description', event.target.value)} /></td>
                          <td><input aria-label={`Item ${index + 1} category`} value={item.category || ''} onChange={event => updateItem(index, 'category', event.target.value)} /></td>
                          <td><input aria-label={`Item ${index + 1} quantity`} value={item.quantity || ''} onChange={event => updateItem(index, 'quantity', event.target.value)} /></td>
                          <td><input aria-label={`Item ${index + 1} unit price`} value={item.unit_price || ''} onChange={event => updateItem(index, 'unit_price', event.target.value)} /></td>
                          <td><input aria-label={`Item ${index + 1} total`} value={item.total || ''} onChange={event => updateItem(index, 'total', event.target.value)} /></td>
                          <td>
                            <button className="text-button danger-text" type="button" onClick={() => {
                              setItems(current => current.filter((_, itemIndex) => itemIndex !== index))
                              setResult(current => current ? { ...current, saved: false } : current)
                            }}>
                              <Trash2 size={13} /> Remove
                            </button>
                          </td>
                        </tr>
                      ))}
                      {items.length === 0 && <tr><td colSpan={6} className="empty-state">No line items detected. Add rows when needed.</td></tr>}
                    </tbody>
                  </table>
                </div>

                <details className="raw-ocr">
                  <summary>Complete raw OCR text</summary>
                  <pre>{result.extracted_text || 'No readable text was returned.'}</pre>
                </details>

                <div className="review-save-actions">
                  <label>
                    <input type="checkbox" checked={includeRawText} onChange={event => setIncludeRawText(event.target.checked)} />
                    Include raw text in export
                  </label>
                  <div>
                    <button className="secondary-button" type="button" onClick={downloadExcel} disabled={working !== ''}>
                      <FileSpreadsheet size={14} /> {working === 'excel' ? 'Generating Excel…' : 'Download Excel'}
                    </button>
                    <button className="secondary-button" type="button" onClick={downloadPdf} disabled={working !== ''}>
                      <FileText size={14} /> {working === 'pdf' ? 'Generating PDF…' : 'Download PDF'}
                    </button>
                    <button className="primary-button" type="button" onClick={saveCorrections} disabled={working !== ''}>
                      <Save size={14} /> {working === 'save' ? 'Saving…' : 'Save corrections'}
                    </button>
                  </div>
                </div>
              </>
            )}

            {!result && (
              <div className="empty-state" style={{ marginTop: '20px', border: '1px dashed rgba(255,255,255,0.1)', borderRadius: '12px' }}>
                <ScanSearch size={28} style={{ margin: '0 auto 10px', color: '#ff6b70' }} />
                <div>Click &ldquo;Run OCR Extraction&rdquo; above to extract merchant, payment, and line-item data from this document.</div>
              </div>
            )}
          </div>
        </section>
      )}
      {!selectedReceipt && (
        <section className="panel empty-state">
          {receipts.length > 0 ? 'Select a document to review.' : 'Upload a document to begin OCR review.'}
        </section>
      )}
    </div>
  )
}

export default ReceiptReview
