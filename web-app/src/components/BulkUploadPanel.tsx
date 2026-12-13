import { useCallback, useEffect, useRef, useState, type DragEvent } from 'react'
import {
  Camera,
  Check,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  FileDown,
  FileText,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Trash2,
  UploadCloud,
  X,
} from 'lucide-react'
import {
  generateGroupedBatchPdf,
  getErrorMessage,
  getReceiptBatch,
  listExtractionTemplates,
  listReceiptBatches,
  saveConsolidatedPdf,
  saveReceiptExtraction,
  scanReceiptBatch,
  uploadReceiptsBulk,
  type ExtractedField,
  type OcrResult,
  type ReceiptBatchSummary,
  type ReceiptCategory,
  type ReceiptLineItem,
} from '../services/backend'

type UploadStatus = 'pending' | 'processing' | 'completed' | 'failed'

interface QueueItem {
  id: string
  file: File
  previewUrl: string | null
  source?: 'file' | 'camera'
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
  geminiOcrEnabled: boolean
  onGeminiOcrPreferenceChange: (enabled: boolean) => Promise<void>
  onProcessed: () => void
  onReviewReceipt: (receiptId: number) => void
}

const MAX_FILE_SIZE = 10 * 1024 * 1024
const ACCEPTED_EXTENSIONS = /\.(jpe?g|png|webp|pdf)$/i
const ACTIVE_BATCH_KEY = 'receipt_active_batch_id'
const PROCESSING_STAGES = [
  'Uploading files',
  'Preparing combined document',
  'Extracting text',
  'Organizing information',
  'Generating final PDF',
  'Completed',
] as const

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

function BulkUploadPanel({
  categories = [],
  geminiOcrEnabled,
  onGeminiOcrPreferenceChange,
  onProcessed,
  onReviewReceipt,
}: BulkUploadPanelProps) {
  const [queue, setQueue] = useState<QueueItem[]>([])
  const [batchHistory, setBatchHistory] = useState<ReceiptBatchSummary[]>([])
  const [defaultTemplateId, setDefaultTemplateId] = useState<number | null>(null)
  const [selectedCategoryId, setSelectedCategoryId] = useState<number | null>(null)
  const [activeBatchId, setActiveBatchId] = useState<string | null>(null)
  const [stage, setStage] = useState<number>(-1)
  const [processing, setProcessing] = useState(false)
  const [exportingPdf, setExportingPdf] = useState(false)
  const [reportAvailable, setReportAvailable] = useState(false)
  const [batchTitle, setBatchTitle] = useState('')
  const [includeRawText, setIncludeRawText] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [error, setError] = useState('')
  const [cameraOpen, setCameraOpen] = useState(false)
  const [cameraStarting, setCameraStarting] = useState(false)
  const [cameraError, setCameraError] = useState('')
  const [facingMode, setFacingMode] = useState<'environment' | 'user'>('environment')
  const [videoDevices, setVideoDevices] = useState<MediaDeviceInfo[]>([])
  const [activeDeviceIndex, setActiveDeviceIndex] = useState(0)
  const [retakeItemId, setRetakeItemId] = useState<string | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const videoRef = useRef<HTMLVideoElement>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const cameraSeqRef = useRef(0)
  const queueRef = useRef<QueueItem[]>([])

  const restoreBatch = useCallback(async (batchId: string) => {
    try {
      const batch = await getReceiptBatch(batchId)
      queueRef.current.forEach(item => {
        if (item.previewUrl) URL.revokeObjectURL(item.previewUrl)
      })
      setQueue(batch.receipts.map(({ receipt, extraction }) => ({
        id: `receipt:${receipt.id}`,
        file: new File([], receipt.original_filename),
        previewUrl: null,
        status: receipt.processing_status === 'processed'
          ? 'completed'
          : receipt.processing_status === 'failed' ? 'failed' : 'pending',
        progress: receipt.processing_status === 'uploaded' ? 0 : 100,
        error: receipt.processing_status === 'failed' ? 'Extraction failed. Retry this batch to try again.' : '',
        receiptId: receipt.id,
        engine: extraction?.engine ?? null,
        categoryId: receipt.category_id,
        result: extraction,
        fields: extraction?.fields ?? [],
        items: extraction?.items ?? [],
        dirty: false,
        saving: false,
        savedMessage: '',
        expanded: false,
      })))
      setActiveBatchId(batchId)
      localStorage.setItem(ACTIVE_BATCH_KEY, batchId)
      setReportAvailable(batch.report_available)
      setStage(batch.report_available ? 5 : -1)
      setError('')
    } catch (requestError) {
      localStorage.removeItem(ACTIVE_BATCH_KEY)
      setActiveBatchId(null)
      setError(getErrorMessage(requestError, 'Could not restore the saved receipt batch.'))
    }
  }, [])

  const refreshBatchHistory = useCallback(async () => {
    try {
      setBatchHistory(await listReceiptBatches())
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not load saved receipt batches.'))
    }
  }, [])

  useEffect(() => {
    let active = true
    listExtractionTemplates()
      .then(data => {
        if (!active) return
        if (data.length) setDefaultTemplateId(data[0].id)
      })
      .catch(() => {
        // Default Receipt extraction fallback is handled by the backend when template_id is omitted.
      })
    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    if (!geminiOcrEnabled) {
      void onGeminiOcrPreferenceChange(true)
    }
  }, [geminiOcrEnabled, onGeminiOcrPreferenceChange])

  useEffect(() => {
    void refreshBatchHistory()
    const savedBatchId = localStorage.getItem(ACTIVE_BATCH_KEY)
    if (!savedBatchId) return
    setActiveBatchId(savedBatchId)
    void restoreBatch(savedBatchId)
  }, [refreshBatchHistory, restoreBatch])

  useEffect(() => {
    queueRef.current = queue
  }, [queue])

  const stopCameraStream = useCallback(() => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach(track => track.stop())
      streamRef.current = null
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null
    }
  }, [])

  useEffect(() => () => {
    stopCameraStream()
    queueRef.current.forEach(item => {
      if (item.previewUrl) URL.revokeObjectURL(item.previewUrl)
    })
  }, [stopCameraStream])

  useEffect(() => {
    if (cameraOpen && videoRef.current && streamRef.current && videoRef.current.srcObject !== streamRef.current) {
      videoRef.current.srcObject = streamRef.current
      void videoRef.current.play().catch(() => undefined)
    }
  }, [cameraOpen, cameraStarting])

  function describeCameraError(err: unknown): string {
    if (err instanceof DOMException) {
      if (err.name === 'NotAllowedError' || err.name === 'PermissionDeniedError') {
        return 'Camera permission was denied. Please allow camera access in your browser settings and try again.'
      }
      if (err.name === 'NotFoundError' || err.name === 'DevicesNotFoundError') {
        return 'No camera was detected on this device. Connect a webcam or upload files via drag-and-drop.'
      }
      if (err.name === 'NotReadableError' || err.name === 'TrackStartError') {
        return 'Your camera is currently in use by another application. Close the other app and try again.'
      }
      if (err.name === 'SecurityError') {
        return 'Camera access requires a secure connection (HTTPS or localhost).'
      }
    }
    return 'Unable to access the camera. Please check browser permissions and try again.'
  }

  async function startCamera(options?: { preferredFacing?: 'environment' | 'user'; deviceId?: string }) {
    setCameraOpen(true)
    setCameraError('')
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setCameraError('Camera capture is not supported in this browser or requires HTTPS / localhost.')
      return
    }
    stopCameraStream()
    setCameraStarting(true)
    const preferredFacing = options?.preferredFacing ?? facingMode
    try {
      let stream: MediaStream
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          video: options?.deviceId
            ? { deviceId: { exact: options.deviceId } }
            : { facingMode: { ideal: preferredFacing } },
          audio: false,
        })
      } catch (constraintErr) {
        if (constraintErr instanceof DOMException && constraintErr.name === 'OverconstrainedError') {
          stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false })
        } else {
          throw constraintErr
        }
      }
      streamRef.current = stream
      if (videoRef.current) {
        videoRef.current.srcObject = stream
        await videoRef.current.play().catch(() => undefined)
      }
      if (navigator.mediaDevices.enumerateDevices) {
        const devices = await navigator.mediaDevices.enumerateDevices()
        const cameras = devices.filter(device => device.kind === 'videoinput')
        setVideoDevices(cameras)
        const activeTrack = stream.getVideoTracks()[0]
        const activeId = activeTrack?.getSettings().deviceId
        if (activeId) {
          const idx = cameras.findIndex(cam => cam.deviceId === activeId)
          if (idx >= 0) setActiveDeviceIndex(idx)
        }
      }
    } catch (err) {
      stopCameraStream()
      setCameraError(describeCameraError(err))
    } finally {
      setCameraStarting(false)
    }
  }

  function closeCamera() {
    stopCameraStream()
    setCameraOpen(false)
    setCameraError('')
    setRetakeItemId(null)
  }

  function switchCamera() {
    if (videoDevices.length > 1) {
      const nextIndex = (activeDeviceIndex + 1) % videoDevices.length
      setActiveDeviceIndex(nextIndex)
      void startCamera({ deviceId: videoDevices[nextIndex].deviceId })
      return
    }
    const nextFacing = facingMode === 'environment' ? 'user' : 'environment'
    setFacingMode(nextFacing)
    void startCamera({ preferredFacing: nextFacing })
  }

  function capturePhoto() {
    const video = videoRef.current
    if (!video || video.videoWidth === 0 || video.videoHeight === 0) {
      setCameraError('Camera preview is still loading. Please wait a moment before capturing.')
      return
    }
    const canvas = document.createElement('canvas')
    canvas.width = video.videoWidth
    canvas.height = video.videoHeight
    const ctx = canvas.getContext('2d')
    if (!ctx) {
      setCameraError('Could not capture image from camera.')
      return
    }
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height)
    canvas.toBlob(
      blob => {
        if (!blob) {
          setCameraError('Could not encode captured photo.')
          return
        }
        const seq = ++cameraSeqRef.current
        const file = new File([blob], `camera-receipt-${Date.now()}-${seq}.jpg`, { type: 'image/jpeg' })
        if (retakeItemId) {
          const targetId = retakeItemId
          setQueue(current => current.map(item => {
            if (item.id !== targetId) return item
            if (item.previewUrl) URL.revokeObjectURL(item.previewUrl)
            return {
              ...item,
              file,
              previewUrl: URL.createObjectURL(file),
              source: 'camera',
              status: 'pending',
              progress: 0,
              error: '',
            }
          }))
          setRetakeItemId(null)
          setStage(-1)
          setReportAvailable(false)
        } else {
          addFiles([file], 'camera')
        }
      },
      'image/jpeg',
      0.92,
    )
  }

  function addFiles(files: FileList | File[], source: 'file' | 'camera' = 'file') {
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
        source,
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
    setStage(-1)
    setReportAvailable(false)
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
    const itemsNeedingUpload = selectedItems.filter(item => item.receiptId === null)
    if (itemsNeedingUpload.length > 0 && categories.length > 0 && selectedCategoryId === null) {
      setError('Please select one category for this batch before processing.')
      return
    }
    setProcessing(true)
    setError('')
    let batchId = activeBatchId
    let extractionCompleted = false
    const itemIdByReceiptId = new Map<number, string>()
    queue.forEach(item => {
      if (item.receiptId !== null) itemIdByReceiptId.set(item.receiptId, item.id)
    })
    try {
      if (!geminiOcrEnabled) {
        await onGeminiOcrPreferenceChange(true)
      }
      if (itemsNeedingUpload.length > 0) {
        setStage(0)
        const uploadIds = new Set(itemsNeedingUpload.map(item => item.id))
        setQueue(current => current.map(row => uploadIds.has(row.id)
          ? { ...row, status: 'processing', progress: 8, error: '' }
          : row))
        const uploaded = await uploadReceiptsBulk(
          itemsNeedingUpload.map(item => item.file),
          batchId,
          percentage => {
            if (percentage >= 30) setStage(1)
            setQueue(current => current.map(row => uploadIds.has(row.id)
              ? { ...row, progress: Math.max(row.progress, 8 + percentage) }
              : row))
          },
          selectedCategoryId,
        )
        if (uploaded.length !== itemsNeedingUpload.length || !uploaded[0]?.batch_id) {
          throw new Error('The server did not return a complete receipt batch.')
        }
        batchId = uploaded[0].batch_id
        if (uploaded.some(receipt => receipt.batch_id !== batchId)) {
          throw new Error('The server returned receipts from different batches.')
        }
        uploaded.forEach((receipt, index) => {
          const item = itemsNeedingUpload[index]
          if (item) itemIdByReceiptId.set(receipt.id, item.id)
        })
        setQueue(current => current.map(row => {
          const itemIndex = itemsNeedingUpload.findIndex(item => item.id === row.id)
          const receipt = itemIndex >= 0 ? uploaded[itemIndex] : undefined
          return receipt
            ? {
              ...row,
              receiptId: receipt.id,
              categoryId: receipt.category_id ?? selectedCategoryId,
              progress: Math.max(row.progress, 40),
            }
            : row
        }))
        setActiveBatchId(batchId)
        localStorage.setItem(ACTIVE_BATCH_KEY, batchId)
        void refreshBatchHistory()
        onProcessed()
      }

      if (!batchId) throw new Error('Select at least one receipt before processing.')
      setStage(2)
      const batchResult = await scanReceiptBatch(
        batchId,
        selectedCategoryId !== null ? undefined : (defaultTemplateId ?? undefined),
      )
      extractionCompleted = true
      setQueue(current => current.map(row => {
        const result = row.receiptId === null
          ? undefined
          : batchResult.results.find(candidate => candidate.receipt_id === row.receiptId)
        if (!result) return row
        const completed = result.processing_status === 'processed'
        return {
          ...row,
          status: completed ? 'completed' : 'failed',
          progress: 100,
          engine: result.engine,
          result,
          fields: result.fields,
          items: result.items,
          dirty: false,
          error: completed ? '' : result.message || result.warnings.join(' ') || 'No usable receipt data was extracted.',
        }
      }))
      const processedSuccessCount = batchResult.results.filter(
        candidate => candidate.processing_status === 'processed',
      ).length
      if (processedSuccessCount === 0) {
        setReportAvailable(false)
        setStage(-1)
        setError('OCR extraction failed for all receipts in this batch. Review the per-file errors below and retry.')
        void refreshBatchHistory()
        onProcessed()
        return
      }
      setStage(3)
      setStage(4)
      const report = await generateGroupedBatchPdf(batchId, batchTitle.trim() || null, includeRawText)
      setReportAvailable(Boolean(report.blob.size))
      setError(
        processedSuccessCount < batchResult.results.length
          ? `${processedSuccessCount} of ${batchResult.results.length} receipt(s) extracted; ${batchResult.results.length - processedSuccessCount} failed.`
          : '',
      )
      setStage(5)
      void refreshBatchHistory()
      onProcessed()
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Batch upload or processing failed.'))
      if (!extractionCompleted) {
        const selectedIds = new Set(selectedItems.map(item => item.id))
        setQueue(current => current.map(row => selectedIds.has(row.id)
          ? { ...row, status: 'failed', progress: 100 }
          : row))
      }
    } finally {
      setProcessing(false)
    }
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

  async function saveItemExtraction(item: QueueItem): Promise<boolean> {
    if (item.receiptId === null) return false
    setQueue(current => current.map(row => (
      row.id === item.id ? { ...row, saving: true, savedMessage: '' } : row
    )))
    try {
      const saved = await saveReceiptExtraction(item.receiptId, {
        fields: item.fields,
        items: item.items,
        template_id: item.result?.template_id ?? defaultTemplateId,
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
      setReportAvailable(false)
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
    if (!uploadedItems.length || !activeBatchId || exportingPdf) return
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
      const report = await generateGroupedBatchPdf(activeBatchId, batchTitle.trim() || null, includeRawText)
      setReportAvailable(true)
      void refreshBatchHistory()
      saveConsolidatedPdf(report.blob, report.filename)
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
    <section className="panel bulk-upload-panel page-enter">
      <div className="section-heading">
        <div>
          <h2>Upload Receipts &amp; Run OCR</h2>
          <p>Drop multiple receipt images or PDFs, assign a category or template, extract fields, and export a consolidated report.</p>
        </div>
        {queue.length > 0 && (
          <span className="period-tag tabular-nums">{queue.length} queued</span>
        )}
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
          disabled={processing}
          onChange={event => {
            if (event.target.files) addFiles(event.target.files)
            event.target.value = ''
          }}
        />
        <div className="upload-symbol">
          <UploadCloud size={26} />
        </div>
        <h3>Drag and drop receipts here</h3>
        <p>Click to select files or drop a batch directly onto this zone</p>
        <span>Supported formats: JPG, JPEG, PNG, WEBP, PDF · Maximum 10 MB per file</span>
      </label>

      <div className="bulk-source-actions">
        <button className="secondary-button" type="button" disabled={processing} onClick={() => void startCamera()}>
          <Camera size={15} /> Camera
        </button>
        <label className="engine-choice">
          Saved batches
          <select
            value={batchHistory.some(batch => batch.batch_id === activeBatchId) ? activeBatchId ?? '' : ''}
            onChange={event => {
              if (event.target.value) void restoreBatch(event.target.value)
            }}
          >
            <option value="">Select a saved batch</option>
            {batchHistory.map(batch => (
              <option key={batch.batch_id} value={batch.batch_id}>
                {new Date(batch.created_at).toLocaleString()} · {batch.receipt_count} receipt(s) · {batch.processing_status}
              </option>
            ))}
          </select>
        </label>
        <label className="engine-choice">
          Batch category *
          <select
            aria-label="Receipt category before upload"
            value={selectedCategoryId ?? ''}
            disabled={processing}
            onChange={event => setSelectedCategoryId(event.target.value ? Number(event.target.value) : null)}
          >
            <option value="">Select a category for this batch…</option>
            {categories
              .filter(category => category.name.trim().toLowerCase() !== 'added transactions')
              .map(category => (
                <option key={category.id} value={category.id}>{category.name}</option>
              ))}
          </select>
        </label>
      </div>

      {cameraOpen && (
        <div className="camera-capture-panel" role="region" aria-label="Camera capture">
          <div className="camera-capture-header">
            <div>
              <strong>Live Camera Capture</strong>
              <p className="notice" style={{ margin: '2px 0 0' }}>
                {retakeItemId
                  ? 'Retaking selected photo — click Capture Photo to replace it.'
                  : 'Capture one or more receipt photos consecutively. Click Done when finished.'}
              </p>
            </div>
            <div className="row-actions">
              {videoDevices.length > 1 && (
                <button
                  className="secondary-button"
                  type="button"
                  disabled={cameraStarting}
                  onClick={switchCamera}
                >
                  <RefreshCw size={14} /> Switch Camera
                </button>
              )}
              <button className="secondary-button" type="button" onClick={closeCamera}>
                <X size={14} /> Done / Close Camera
              </button>
            </div>
          </div>

          {cameraError ? (
            <div className="app-alert" role="alert">
              <span>{cameraError}</span>
              <button
                className="secondary-button"
                type="button"
                onClick={() => void startCamera()}
              >
                Retry Camera
              </button>
            </div>
          ) : (
            <div className="camera-preview-frame">
              <video ref={videoRef} autoPlay playsInline muted />
              {cameraStarting && (
                <div className="camera-loading-overlay">Starting camera…</div>
              )}
            </div>
          )}

          <div className="camera-capture-actions">
            {retakeItemId && (
              <button
                className="secondary-button"
                type="button"
                onClick={() => setRetakeItemId(null)}
              >
                Cancel Retake
              </button>
            )}
            <button
              className="primary-button"
              type="button"
              disabled={cameraStarting || Boolean(cameraError)}
              onClick={capturePhoto}
            >
              <Camera size={15} /> {retakeItemId ? 'Capture Replacement' : 'Capture Photo'}
            </button>
          </div>

          {queue.some(item => item.source === 'camera' && item.receiptId === null) && (
            <div className="camera-captures-strip">
              {queue
                .filter(item => item.source === 'camera' && item.receiptId === null)
                .map((item, idx) => (
                  <div key={item.id} className={`camera-capture-thumb ${retakeItemId === item.id ? 'retaking' : ''}`}>
                    {item.previewUrl && <img src={item.previewUrl} alt={`Captured receipt ${idx + 1}`} />}
                    <div className="camera-thumb-actions">
                      <button
                        className="text-button"
                        type="button"
                        onClick={() => setRetakeItemId(item.id)}
                      >
                        <RotateCcw size={12} /> Retake
                      </button>
                      <button
                        className="text-button danger-text"
                        type="button"
                        onClick={() => {
                          if (retakeItemId === item.id) setRetakeItemId(null)
                          removeFile(item.id)
                        }}
                      >
                        <Trash2 size={12} /> Remove
                      </button>
                    </div>
                  </div>
                ))}
            </div>
          )}
        </div>
      )}

      {selectedCategoryId !== null && (() => {
        const selectedCategory = categories.find(c => c.id === selectedCategoryId)
        if (!selectedCategory) return null
        return (
          <div className="category-upload-preview">
            <strong>{selectedCategory.name} fields ({selectedCategory.fields.length}):</strong>{' '}
            <span>
              {selectedCategory.fields.length > 0
                ? selectedCategory.fields
                  .map(f => `${f.label}${f.required ? ' *' : ''}`)
                  .join(' · ')
                : 'No custom fields configured yet (manage in Categories).'}
            </span>
          </div>
        )
      })()}

      {error && <div className="app-alert" role="alert" style={{ marginTop: '14px' }}>{error}</div>}

      {queue.length > 0 && (
        <>
          <div className="batch-progress" role="status" aria-live="polite">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '8px' }}>
              <strong style={{ color: '#3B2F20', fontSize: '13px' }}>
                {stage >= 0 ? PROCESSING_STAGES[stage] : 'Batch ready for processing'}
              </strong>
              {reportAvailable && (
                <span className="status-badge verified">
                  <span />Consolidated report ready
                </span>
              )}
            </div>
            <ol>
              {PROCESSING_STAGES.map((label, index) => (
                <li key={label} aria-current={index === stage ? 'step' : undefined}>
                  {index < stage && <Check size={11} style={{ display: 'inline', marginRight: '4px' }} />}
                  {label}
                </li>
              ))}
            </ol>
          </div>

          <div className="batch-progress">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '8px' }}>
              <span className="tabular-nums">Total: {queue.length} · Extracted: {completed} · Failed: {failed} · Pending: {queue.length - completed - failed} · Progress: {overallProgress}%</span>
            </div>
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
                        : (
                          <div className="file-preview-icon">
                            <FileText size={20} />
                          </div>
                        )}
                    <div className="upload-file-details">
                      <strong title={item.file.name}>{item.file.name}</strong>
                      <span className="tabular-nums">
                        {item.file.size ? `${(item.file.size / 1024).toFixed(1)} KB` : 'Saved file'} ·{' '}
                        <span className={`status-badge ${item.status === 'completed' ? 'verified' : item.status === 'failed' ? 'failed' : 'pending'}`} style={{ padding: '2px 7px', fontSize: '10px' }}>
                          <span />{item.status}
                        </span>
                        {merchant ? ` · ${merchant}` : ''}
                        {receiptDate ? ` · ${receiptDate}` : ''}
                        {total ? ` · Total: ${total}` : ''}
                        {item.items.length ? ` · ${item.items.length} item(s)` : ''}
                      </span>
                      <progress value={item.progress} max="100">{item.progress}%</progress>
                      {item.error && <small className="danger-text">{item.error}</small>}
                      {item.savedMessage && <small className="saved-text">{item.savedMessage}</small>}
                    </div>
                    <div className="row-actions">
                      {(item.status === 'completed' || (item.result && item.fields.length > 0)) && (
                        <button className="secondary-button" style={{ padding: '6px 10px', fontSize: '11.5px' }} type="button" onClick={() => toggleExpanded(item.id)}>
                          {item.expanded ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                          {item.expanded ? 'Hide Fields' : 'Edit Fields'}
                        </button>
                      )}
                      {item.status === 'completed' && item.receiptId !== null && (
                        <button className="text-button" type="button" onClick={() => onReviewReceipt(item.receiptId!)}>
                          <ExternalLink size={13} /> Full Review
                        </button>
                      )}
                      {item.status === 'failed' && (
                        <button className="text-button" type="button" disabled={processing} onClick={() => void processQueue([item])}>
                          <RotateCcw size={13} /> Retry
                        </button>
                      )}
                      {item.receiptId === null && item.status !== 'processing' && item.source === 'camera' && (
                        <button
                          className="text-button"
                          type="button"
                          onClick={() => {
                            setRetakeItemId(item.id)
                            if (!cameraOpen) void startCamera()
                          }}
                        >
                          <RotateCcw size={13} /> Retake
                        </button>
                      )}
                      {item.receiptId === null && item.status !== 'processing' && (
                        <button className="text-button danger-text" type="button" onClick={() => removeFile(item.id)}>
                          <Trash2 size={13} /> Remove
                        </button>
                      )}
                    </div>
                  </div>

                  {item.expanded && (
                    <div className="batch-inline-editor">
                      {item.result?.warnings && item.result.warnings.length > 0 && (
                        <div className="review-warning">{item.result.warnings.join(' ')}</div>
                      )}
                      {EXTRACTION_SECTIONS.map(section => {
                        const indexedFields = item.fields
                          .map((field, index) => ({ field, index }))
                          .filter(({ field }) => (field.section || inferFieldSection(field.key, field.label)) === section.key)
                        return (
                          <div key={section.key} className="extraction-section" style={{ marginTop: 0 }}>
                            <div className="section-heading">
                              <h4>{section.title}</h4>
                              <button className="text-button" type="button" onClick={() => addCustomField(item.id, section.key)}>
                                <Plus size={13} /> Add field
                              </button>
                            </div>
                            {indexedFields.length > 0 && (
                              <div className="review-fields">
                                {indexedFields.map(({ field, index }) => (
                                  <label key={`${field.key}-${index}`} className={`form-field ${field.confidence === 'review' ? 'uncertain-field' : field.confidence === 'not_found' ? 'missing-field' : ''}`}>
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

                      <div className="extraction-section" style={{ marginTop: 0 }}>
                        <div className="section-heading">
                          <h4>Product / Item Details</h4>
                          <button className="text-button" type="button" onClick={() => addQueueItemRow(item.id)}>
                            <Plus size={13} /> Add item
                          </button>
                        </div>
                        <div className="table-wrapper" style={{ marginTop: '10px' }}>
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
                                      <Trash2 size={13} /> Remove
                                    </button>
                                  </td>
                                </tr>
                              ))}
                              {item.items.length === 0 && (
                                <tr>
                                  <td colSpan={6} className="empty-state">No line items extracted.</td>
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
                          <Save size={14} /> {item.saving ? 'Saving…' : item.dirty ? 'Save Changes' : 'Saved'}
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
                setActiveBatchId(null)
                localStorage.removeItem(ACTIVE_BATCH_KEY)
                setReportAvailable(false)
                setStage(-1)
              }}
            >
              <RotateCcw size={14} /> Start new batch
            </button>
            <button
              className="primary-button"
              type="button"
              disabled={processing || !queue.some(item => item.status === 'pending' || item.status === 'failed')}
              onClick={() => void processQueue()}
            >
              <Play size={14} /> {processing ? 'Processing…' : 'Process All'}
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
              <label className="cloud-consent" style={{ margin: 0 }}>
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
                <FileDown size={15} /> {exportingPdf ? 'Generating PDF…' : `DOWNLOAD CONSOLIDATED PDF (${uploadedCount})`}
              </button>
            </div>
          )}
        </>
      )}
    </section>
  )
}

export default BulkUploadPanel
