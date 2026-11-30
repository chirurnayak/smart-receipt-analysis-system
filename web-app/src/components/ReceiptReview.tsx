import axios from 'axios'
import { useEffect, useMemo, useState } from 'react'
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
  type OcrEngine,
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
  const [fields, setFields] = useState<ExtractedField[]>([])
  const [items, setItems] = useState<ReceiptLineItem[]>([])
  const [result, setResult] = useState<OcrResult | null>(null)
  const [engine, setEngine] = useState<OcrEngine>('gemini')
  const [geminiConsent, setGeminiConsent] = useState(false)
  const [language, setLanguage] = useState<OcrLanguage>('eng+kan')
  const [previewUrl, setPreviewUrl] = useState('')
  const [includeRawText, setIncludeRawText] = useState(false)
  const [templateLoading, setTemplateLoading] = useState(false)
  const [working, setWorking] = useState('')
  const [error, setError] = useState('')

  const selectedReceipt = useMemo(
    () => receipts.find(receipt => receipt.id === receiptId) || null,
    [receiptId, receipts],
  )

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
    setResult(null)
    setFields([])
    setItems([])
    setError('')
    if (receiptId === null) {
      setPreviewUrl('')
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
    setReceiptId(nextId)
    setGeminiConsent(false)
    onReceiptSelected(nextId)
  }

  function chooseTemplate(value: string) {
    const nextId = Number(value)
    const nextTemplate = templates.find(template => template.id === nextId)
    if (!nextTemplate) return
    const previousValues = new Map(fields.map(field => [field.key, field]))
    setTemplateId(nextId)
    setGeminiConsent(false)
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
    if (receiptId === null || templateId === null) return
    setWorking('ocr')
    setError('')
    try {
      const data = await scanReceipt(receiptId, engine, language, templateId, geminiConsent)
      setResult(data)
      setFields(data.fields)
      setItems(data.items)
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'OCR processing failed.'))
    } finally {
      setWorking('')
      if (engine === 'gemini') setGeminiConsent(false)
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
    setGeminiConsent(false)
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
    setGeminiConsent(false)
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
    setGeminiConsent(false)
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

  return (
    <div className="receipt-workspace">
      <section className="panel">
        <div className="section-heading">
          <div>
            <h2>Document and extraction fields</h2>
            <p>Templates and uploaded documents are private to your account.</p>
          </div>
        </div>
        <div className="receipt-workspace-toolbar">
          <label className="form-field">
            <span>Document</span>
            <select value={receiptId ?? ''} onChange={event => chooseReceipt(event.target.value)}>
              <option value="">Select a document</option>
              {receipts.map(receipt => (
                <option key={receipt.id} value={receipt.id}>{receipt.original_filename}</option>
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

        <div className="template-editor">
          <div className="section-heading">
            <div>
              <h3>Customize extraction fields</h3>
              <p>Enable fields to extract, change their labels, or add your own.</p>
            </div>
          </div>
          <div className="receipt-workspace-toolbar">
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
                  Remove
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
            <button className="secondary-button" type="button" onClick={addTemplateField}>＋ Add field</button>
            <button className="secondary-button" type="button" onClick={createTemplate} disabled={templateLoading || templateFields.length === 0}>
              New template
            </button>
            <button className="secondary-button danger-text" type="button" onClick={removeTemplate} disabled={templateLoading || templates.length <= 1}>
              Delete template
            </button>
            <button className="primary-button" type="button" onClick={saveTemplate} disabled={templateLoading || !templateName.trim()}>
              {templateLoading ? 'Saving…' : 'Save field preferences'}
            </button>
          </div>
        </div>
      </section>

      {error && <div className="app-alert" role="alert">{error}</div>}

      {selectedReceipt && (
        <section className="receipt-review-grid">
          <div className="panel receipt-preview">
            <div className="section-heading">
              <div>
                <h2>Original document</h2>
                <p>{selectedReceipt.original_filename}</p>
              </div>
              <button className="text-button" type="button" onClick={downloadOriginal} disabled={working !== ''}>
                Download original
              </button>
            </div>
            {previewUrl && selectedReceipt.original_filename.toLowerCase().endsWith('.pdf')
              ? <iframe title="Receipt preview" src={previewUrl} />
              : previewUrl
                ? <img src={previewUrl} alt={`Preview of ${selectedReceipt.original_filename}`} />
                : <div className="empty-state">Loading document preview…</div>}
          </div>

          <div className="panel extraction-panel">
            <div className="section-heading">
              <div>
                <h2>OCR review</h2>
                <p>Review every suggested value before saving.</p>
              </div>
              <span className={`status-badge ${result?.saved ? 'verified' : 'pending'}`}>
                <span />{result?.saved ? 'Saved' : 'Needs review'}
              </span>
            </div>
            <div className="receipt-workspace-toolbar">
              <label className="form-field">
                <span>OCR engine</span>
                <select value={engine} onChange={event => {
                  setEngine(event.target.value as OcrEngine)
                  setGeminiConsent(false)
                }}>
                  <option value="gemini">Gemini · visual extraction (Google cloud)</option>
                  <option value="tesseract">Tesseract · printed text</option>
                  <option value="paddle">PaddleOCR · printed text</option>
                  <option value="trocr">TrOCR · English handwriting</option>
                </select>
              </label>
              <label className="form-field">
                <span>OCR language</span>
                <select value={language} onChange={event => setLanguage(event.target.value as OcrLanguage)}>
                  <option value="eng+kan">English + Kannada</option>
                  <option value="eng">English</option>
                  <option value="kan">Kannada</option>
                </select>
              </label>
            </div>
            {engine === 'gemini' && (
              <div className="gemini-consent">
                <label>
                  <input
                    type="checkbox"
                    checked={geminiConsent}
                    onChange={event => setGeminiConsent(event.target.checked)}
                  />
                  I agree to send this original document and selected field definitions to Google for processing.
                </label>
                <p>
                  The document is sent only when Gemini is selected and this box is checked. Choose a local OCR
                  engine to keep processing on this computer.
                </p>
              </div>
            )}
            <button className="primary-button" type="button" onClick={runOcr} disabled={working !== '' || templateId === null || (engine === 'gemini' && !geminiConsent)}>
              {working === 'ocr' ? 'Processing…' : 'Run OCR / re-extract'}
            </button>
            {result?.engine && <p className="notice">Engine used: {result.engine}</p>}
            {result?.warnings.map((warning, index) => (
              <p className="review-warning" role="status" key={`${warning}-${index}`}>{warning}</p>
            ))}

            {result && (
              <>
                {result.message && <p className="notice">{result.message}</p>}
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
                          ＋ Add field
                        </button>
                      </div>
                      <div className="review-fields">
                        {sectionFields.map(field => {
                          const isMultiline = (field.value || '').includes('\n') ||
                            /address|note|term|other_extracted_information/.test(field.key)
                          return (
                            <label
                              className={`form-field ${field.confidence === 'review' || field.confidence === 'not_found' ? 'uncertain-field' : ''}`}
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
                                  onChange={event => updateField(field.key, event.target.value)}
                                />
                              ) : (
                                <input
                                  value={field.value || ''}
                                  type={field.key === 'date' ? 'date' : 'text'}
                                  onChange={event => updateField(field.key, event.target.value)}
                                />
                              )}
                            </label>
                          )
                        })}
                        {sectionFields.length === 0 && (
                          <p className="notice">No unclassified text. Use "+ Add field" to add notes or extra details.</p>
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
                    ＋ Add item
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
                          <td><button className="text-button danger-text" type="button" onClick={() => {
                            setItems(current => current.filter((_, itemIndex) => itemIndex !== index))
                            setResult(current => current ? { ...current, saved: false } : current)
                          }}>Remove</button></td>
                        </tr>
                      ))}
                      {items.length === 0 && <tr><td colSpan={6}>No line items detected. Add rows when needed.</td></tr>}
                    </tbody>
                  </table>
                </div>

                <details className="raw-ocr">
                  <summary>Complete raw OCR text</summary>
                  <pre>{result.extracted_text || 'No readable text was returned.'}</pre>
                </details>
                <div className="review-save-actions">
                  <label><input type="checkbox" checked={includeRawText} onChange={event => setIncludeRawText(event.target.checked)} /> Include raw text in export</label>
                  <div>
                    <button className="secondary-button" type="button" onClick={downloadExcel} disabled={working !== ''}>
                      {working === 'excel' ? 'Generating Excel…' : 'Download Excel'}
                    </button>
                    <button className="secondary-button" type="button" onClick={downloadPdf} disabled={working !== ''}>
                      {working === 'pdf' ? 'Generating PDF…' : 'Download PDF'}
                    </button>
                    <button className="primary-button" type="button" onClick={saveCorrections} disabled={working !== ''}>
                      {working === 'save' ? 'Saving…' : 'Save corrections'}
                    </button>
                  </div>
                </div>
              </>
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
