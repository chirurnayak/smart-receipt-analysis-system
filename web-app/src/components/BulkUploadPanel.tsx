import { useEffect, useRef, useState, type DragEvent } from 'react'
import {
  getErrorMessage,
  listExtractionTemplates,
  scanReceipt,
  uploadReceipt,
  type ExtractionTemplate,
  type OcrEngine,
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
}

interface BulkUploadPanelProps {
  onProcessed: () => void
  onReviewReceipt: (receiptId: number) => void
}

const MAX_FILE_SIZE = 10 * 1024 * 1024
const ACCEPTED_EXTENSIONS = /\.(jpe?g|png|pdf)$/i

function BulkUploadPanel({ onProcessed, onReviewReceipt }: BulkUploadPanelProps) {
  const [queue, setQueue] = useState<QueueItem[]>([])
  const [templates, setTemplates] = useState<ExtractionTemplate[]>([])
  const [templateId, setTemplateId] = useState('')
  const [engine, setEngine] = useState<OcrEngine>('gemini')
  const [consent, setConsent] = useState(false)
  const [processing, setProcessing] = useState(false)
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
    let nextIndex = 0
    const worker = async () => {
      while (nextIndex < selectedItems.length) {
        const item = selectedItems[nextIndex]
        nextIndex += 1
        setQueue(current => current.map(row => row.id === item.id
          ? { ...row, status: 'processing', progress: 8, error: '' }
          : row))
        try {
          const receipt = item.receiptId ? { id: item.receiptId } : await uploadReceipt(item.file, percentage => {
            setQueue(current => current.map(row => row.id === item.id
              ? { ...row, progress: Math.max(row.progress, 8 + percentage) }
              : row))
          })
          setQueue(current => current.map(row => row.id === item.id
            ? { ...row, receiptId: receipt.id, progress: Math.max(row.progress, 40) }
            : row))
          onProcessed()
          const result = await scanReceipt(
            receipt.id,
            engine,
            'eng+kan',
            templateId ? Number(templateId) : undefined,
            engine === 'gemini' && consent,
          )
          if (result.processing_status !== 'processed') {
            throw new Error(result.message || 'No usable receipt data was extracted.')
          }
          setQueue(current => current.map(row => row.id === item.id
            ? { ...row, status: 'completed', progress: 100, engine: result.engine }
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

  const completed = queue.filter(item => item.status === 'completed').length
  const failed = queue.filter(item => item.status === 'failed').length
  const overallProgress = queue.length
    ? Math.round(queue.reduce((total, item) => total + item.progress, 0) / queue.length)
    : 0

  return (
    <section className="panel bulk-upload-panel">
      <div className="section-heading">
        <div>
          <h2>Upload Receipts</h2>
          <p>Choose multiple images or PDFs. Each document is uploaded and processed independently.</p>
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
          accept=".jpg,.jpeg,.png,.pdf"
          multiple
          onChange={event => {
            if (event.target.files) addFiles(event.target.files)
            event.target.value = ''
          }}
        />
        <div className="upload-symbol">↑</div>
        <h3>Drag and drop receipts here</h3>
        <p>Or select multiple files from your device</p>
        <span>Supported formats: JPG, JPEG, PNG, PDF (max 10 MB each)</span>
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
            <span>{overallProgress}% overall · {completed} successful · {failed} failed</span>
            <progress value={overallProgress} max="100">{overallProgress}%</progress>
          </div>
          <ul className="upload-queue">
            {queue.map(item => (
              <li key={item.id} className="upload-queue-item">
                {item.previewUrl && item.file.name.toLowerCase().endsWith('.pdf')
                  ? <object className="pdf-preview" data={item.previewUrl} type="application/pdf" aria-label={`Preview of ${item.file.name}`}>PDF</object>
                  : item.previewUrl
                    ? <img src={item.previewUrl} alt={`Preview of ${item.file.name}`} />
                    : <div className="file-preview-icon">{item.file.name.toLowerCase().endsWith('.pdf') ? 'PDF' : 'FILE'}</div>}
                <div className="upload-file-details">
                  <strong title={item.file.name}>{item.file.name}</strong>
                  <span>{(item.file.size / 1024).toFixed(1)} KB · {item.status}{item.engine ? ` · ${item.engine}` : ''}</span>
                  <progress value={item.progress} max="100">{item.progress}%</progress>
                  {item.error && <small className="danger-text">{item.error}</small>}
                </div>
                {item.status === 'completed' && item.receiptId !== null && (
                  <button className="text-button" type="button" onClick={() => onReviewReceipt(item.receiptId!)}>
                    Review
                  </button>
                )}
                {item.status === 'failed' && (
                  <button className="text-button" type="button" disabled={processing} onClick={() => processQueue([item])}>
                    Retry
                  </button>
                )}
                {item.status !== 'processing' && (
                  <button className="text-button danger-text" type="button" onClick={() => removeFile(item.id)}>
                    Remove
                  </button>
                )}
              </li>
            ))}
          </ul>
          <div className="upload-actions">
            <button
              className="secondary-button"
              type="button"
              disabled={processing}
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
        </>
      )}
    </section>
  )
}

export default BulkUploadPanel
