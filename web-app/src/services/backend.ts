import axios from 'axios'
import api from './api'

export interface User {
  id: number
  name: string
  email: string
  gemini_ocr_enabled: boolean
  created_at: string
}

export interface Receipt {
  id: number
  original_filename: string
  upload_date: string
  processing_status: string
  batch_id: string | null
  batch_order: number | null
  category_id: number | null
  category_name: string | null
  entity_group_id: number | null
  entity_name: string | null
  entity_missing: boolean
  transaction_date?: string | null
  financial_year?: string | null
}

export interface EntityGroupHierarchyNode {
  entity_group_id: number | null
  entity_name: string
  address: string | null
  is_missing: boolean
  receipt_count: number
  receipts: Receipt[]
}

export interface CategoryHierarchyNode {
  category_id: number | null
  category_name: string
  color: string
  receipt_count: number
  entities: EntityGroupHierarchyNode[]
}

export interface FinancialYearHierarchyNode {
  financial_year: string
  receipt_count: number
  categories: CategoryHierarchyNode[]
}

export interface ReceiptHierarchy {
  total_receipts: number
  available_financial_years?: string[]
  financial_years?: FinancialYearHierarchyNode[]
  categories: CategoryHierarchyNode[]
}

export interface ReceiptBatchItem {
  receipt: Receipt
  extraction: OcrResult | null
}

export interface ReceiptBatch {
  batch_id: string
  processing_status: string
  created_at: string
  report_available: boolean
  receipts: ReceiptBatchItem[]
}

export interface ReceiptBatchSummary {
  batch_id: string
  processing_status: string
  created_at: string
  receipt_count: number
  report_available: boolean
}

export interface CategoryFieldDefinition {
  key: string
  label: string
  data_type: 'text' | 'number' | 'currency' | 'date'
  enabled: boolean
  required: boolean
  display_order: number
  extract_by_ocr: boolean
  editable: boolean
  description: string
  synonyms: string[]
}

export interface ReceiptCategory {
  id: number
  name: string
  description: string
  color: string
  fields: CategoryFieldDefinition[]
  created_at: string
}

export interface ReceiptFilters {
  category_id?: number
  entity_group_id?: number
  uncategorized?: boolean
  date_from?: string
  date_to?: string
  month?: number
  year?: number
  amount?: string
  amount_min?: string
  amount_max?: string
  merchant?: string
  donor?: string
  receipt_number?: string
  payment_method?: string
  product?: string
  status_filter?: string
}

export interface ReceiptFilterSummary {
  matching_receipts: number
  total_amount: string | number
  highest_amount: string | number | null
  lowest_amount: string | number | null
  unique_donors: number
}

export interface Transaction {
  id: number
  receipt_id: number | null
  category_id?: number | null
  category_name?: string | null
  financial_year?: string | null
  payer_name: string | null
  transaction_id: string | null
  amount: string
  transaction_date: string
  payment_method: string | null
  reference_number: string | null
  duplicate_status: boolean
  created_at: string
}

export interface TransactionPayload {
  receipt_id: number | null
  category_id?: number | null
  payer_name: string | null
  transaction_id: string | null
  amount: string
  transaction_date: string
  payment_method: string | null
  reference_number: string | null
}

export interface OcrField {
  value: string | null
  confidence: string
}

export interface ExtractionFieldDefinition {
  key: string
  label: string
  data_type: 'text' | 'number' | 'currency' | 'date'
  enabled: boolean
  description: string
  synonyms: string[]
}

export interface ExtractionTemplate {
  id: number
  name: string
  document_type: string
  fields: ExtractionFieldDefinition[]
  created_at: string
  updated_at: string
}

export interface ExtractedField {
  key: string
  label: string
  section?: string
  value: string | null
  confidence: 'high' | 'review' | 'not_found' | 'manual'
}

export interface ReceiptLineItem {
  description: string
  category: string | null
  quantity: string | null
  unit_price: string | null
  total: string | null
  confidence: 'high' | 'review' | 'manual'
}

export type OcrEngine = 'gemini' | 'tesseract' | 'paddle' | 'trocr'
export type OcrLanguage = 'eng' | 'kan' | 'eng+kan'

export interface OcrResult {
  receipt_id: number
  processing_status: string
  extracted_text: string | null
  payer_name: OcrField
  transaction_id: OcrField
  transaction_date: OcrField
  amount: OcrField
  payment_method: OcrField
  reference_number: OcrField
  fields: ExtractedField[]
  items: ReceiptLineItem[]
  engine: string | null
  warnings: string[]
  template_id: number | null
  saved: boolean
  message: string | null
}

export interface OcrBatchResult {
  batch_id: string
  processing_status: string
  results: OcrResult[]
}

export interface TransactionFilters {
  payer_name?: string
  transaction_id?: string
  date_from?: string
  date_to?: string
  amount_min?: string
  amount_max?: string
  payment_method?: string
  page?: number
  page_size?: number
  category_id?: number
}

export async function registerUser(name: string, email: string, password: string): Promise<User> {
  const { data } = await api.post<User>('/auth/register', { name, email, password })
  return data
}

export async function loginUser(email: string, password: string): Promise<string> {
  const { data } = await api.post<{ access_token: string; token_type: string }>('/auth/login', { email, password })
  return data.access_token
}

export async function getCurrentUser(): Promise<User> {
  const { data } = await api.get<User>('/users/me')
  return data
}

export async function updateGeminiOcrPreference(enabled: boolean): Promise<User> {
  const { data } = await api.patch<User>('/users/me', { gemini_ocr_enabled: enabled })
  return data
}

export async function listReceipts(filters: ReceiptFilters = {}): Promise<Receipt[]> {
  const { data } = await api.get<Receipt[]>('/receipts', { params: filters })
  return data
}

export async function getReceiptHierarchy(filters: ReceiptFilters = {}): Promise<ReceiptHierarchy> {
  const { data } = await api.get<ReceiptHierarchy>('/receipts/hierarchy', { params: filters })
  return data
}

export async function getReceiptFilterSummary(filters: ReceiptFilters = {}): Promise<ReceiptFilterSummary> {
  const { data } = await api.get<ReceiptFilterSummary>('/receipts/filter-summary', { params: filters })
  return data
}

export async function listCategories(): Promise<ReceiptCategory[]> {
  const { data } = await api.get<ReceiptCategory[]>('/categories')
  return data
}

export async function getCategoryFieldPreset(name: string): Promise<CategoryFieldDefinition[]> {
  const { data } = await api.get<CategoryFieldDefinition[]>('/categories/presets', { params: { name } })
  return data
}

export async function createCategory(
  category: Pick<ReceiptCategory, 'name' | 'description' | 'color'> & { fields?: CategoryFieldDefinition[] },
): Promise<ReceiptCategory> {
  const { data } = await api.post<ReceiptCategory>('/categories', category)
  return data
}

export async function updateCategory(
  id: number,
  category: Pick<ReceiptCategory, 'name' | 'description' | 'color'> & { fields?: CategoryFieldDefinition[] },
): Promise<ReceiptCategory> {
  const { data } = await api.patch<ReceiptCategory>(`/categories/${id}`, category)
  return data
}

export async function updateCategoryFields(
  id: number,
  fields: CategoryFieldDefinition[],
): Promise<ReceiptCategory> {
  const { data } = await api.put<ReceiptCategory>(`/categories/${id}/fields`, { fields })
  return data
}

export async function deleteCategory(id: number): Promise<void> {
  await api.delete(`/categories/${id}`)
}

export async function assignReceiptCategory(receiptId: number, categoryId: number | null): Promise<Receipt> {
  const { data } = await api.patch<Receipt>(`/receipts/${receiptId}/category`, { category_id: categoryId })
  return data
}

export async function updateReceiptEntity(receiptId: number, entityName: string): Promise<Receipt> {
  const { data } = await api.patch<Receipt>(`/receipts/${receiptId}/entity`, { entity_name: entityName })
  return data
}

export async function uploadReceipt(
  file: File,
  onProgress?: (percentage: number) => void,
  categoryId?: number | null,
): Promise<Receipt> {
  const formData = new FormData()
  formData.append('file', file)
  if (categoryId !== undefined && categoryId !== null) {
    formData.append('category_id', String(categoryId))
  }
  const { data } = await api.post<Receipt>('/receipts', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    onUploadProgress: event => {
      if (event.total) onProgress?.(Math.round((event.loaded / event.total) * 30))
    },
  })
  return data
}

export async function uploadReceiptsBulk(
  files: File[],
  batchId?: string | null,
  onProgress?: (percentage: number) => void,
  categoryId?: number | null,
): Promise<Receipt[]> {
  const formData = new FormData()
  for (const file of files) {
    formData.append('files', file)
  }
  if (categoryId !== undefined && categoryId !== null) {
    formData.append('category_id', String(categoryId))
  }
  const { data } = await api.post<Receipt[]>('/receipts/bulk', formData, {
    params: batchId ? { batch_id: batchId } : undefined,
    headers: { 'Content-Type': 'multipart/form-data' },
    onUploadProgress: event => {
      if (event.total) onProgress?.(Math.round((event.loaded / event.total) * 30))
    },
  })
  return data
}

export async function deleteReceipt(receiptId: number): Promise<void> {
  await api.delete(`/receipts/${receiptId}`)
}

export async function downloadReceipt(receipt: Receipt): Promise<void> {
  const { data } = await api.get<Blob>(`/receipts/${receipt.id}/download`, { responseType: 'blob' })
  saveBlob(data, receipt.original_filename)
}

export async function scanReceipt(
  receiptId: number,
  language: OcrLanguage = 'eng+kan',
  templateId?: number,
): Promise<OcrResult> {
  const { data } = await api.post<OcrResult>(`/ocr/${receiptId}`, null, {
    params: { language, template_id: templateId },
  })
  return data
}

export async function scanReceiptBatch(
  batchId: string,
  templateId?: number,
): Promise<OcrBatchResult> {
  const { data } = await api.post<OcrBatchResult>(`/ocr/batches/${batchId}`, null, {
    params: { template_id: templateId },
  })
  return data
}

export async function getReceiptBatch(batchId: string): Promise<ReceiptBatch> {
  const { data } = await api.get<ReceiptBatch>(`/ocr/batches/${batchId}`)
  return data
}

export async function listReceiptBatches(): Promise<ReceiptBatchSummary[]> {
  const { data } = await api.get<ReceiptBatchSummary[]>('/receipts/batches')
  return data
}

export async function listExtractionTemplates(): Promise<ExtractionTemplate[]> {
  const { data } = await api.get<ExtractionTemplate[]>('/ocr/templates')
  return data
}

export async function createExtractionTemplate(
  template: Pick<ExtractionTemplate, 'name' | 'document_type' | 'fields'>,
): Promise<ExtractionTemplate> {
  const { data } = await api.post<ExtractionTemplate>('/ocr/templates', template)
  return data
}

export async function updateExtractionTemplate(
  id: number,
  template: Pick<ExtractionTemplate, 'name' | 'document_type' | 'fields'>,
): Promise<ExtractionTemplate> {
  const { data } = await api.put<ExtractionTemplate>(`/ocr/templates/${id}`, template)
  return data
}

export async function deleteExtractionTemplate(id: number): Promise<void> {
  await api.delete(`/ocr/templates/${id}`)
}

export async function getReceiptExtraction(receiptId: number): Promise<OcrResult> {
  const { data } = await api.get<OcrResult>(`/ocr/${receiptId}/extraction`)
  return data
}

export async function saveReceiptExtraction(
  receiptId: number,
  extraction: Pick<OcrResult, 'fields' | 'items' | 'template_id'>,
): Promise<OcrResult> {
  const { data } = await api.put<OcrResult>(`/ocr/${receiptId}/extraction`, extraction)
  return data
}

export async function getReceiptPreview(receiptId: number): Promise<Blob> {
  const { data } = await api.get<Blob>(`/receipts/${receiptId}/preview`, { responseType: 'blob' })
  return data
}

export type ReceiptExportScope = ReceiptFilters

async function rethrowReadableBlobError(error: unknown): Promise<never> {
  if (axios.isAxiosError(error) && error.response?.data instanceof Blob) {
    try {
      const text = await error.response.data.text()
      const parsed = JSON.parse(text) as { detail?: unknown }
      if (typeof parsed.detail === 'string') {
        throw new Error(parsed.detail)
      }
    } catch (parseError) {
      if (parseError instanceof Error && !(parseError instanceof SyntaxError)) {
        throw parseError
      }
    }
  }
  throw error
}

export async function downloadReceiptPdfs(
  receiptIds: number[],
  includeRawText: boolean,
  scope: ReceiptExportScope = {},
): Promise<void> {
  try {
    const { data, headers } = await api.post<Blob>(
      '/exports/receipts/pdf',
      { ...(receiptIds.length ? { receipt_ids: receiptIds } : {}), ...scope, include_raw_text: includeRawText },
      { responseType: 'blob' },
    )
    const disposition = headers['content-disposition'] as string | undefined
    const filename = disposition?.match(/filename="?([^";]+)"?/i)?.[1] || 'consolidated-receipt-report.pdf'
    saveBlob(data, filename)
  } catch (error) {
    await rethrowReadableBlobError(error)
  }
}

export async function downloadGroupedTemplePdf(
  receiptIds: number[],
  scope: ReceiptExportScope = {},
): Promise<void> {
  const { data, headers } = await api.post<Blob>(
    '/exports/receipts/temple-pdf',
    { ...(receiptIds.length ? { receipt_ids: receiptIds } : {}), ...scope, include_raw_text: false },
    { responseType: 'blob' },
  )
  const disposition = headers['content-disposition'] as string | undefined
  const filename = disposition?.match(/filename="?([^";]+)"?/i)?.[1] || 'temple-donation-report.pdf'
  saveBlob(data, filename)
}

export async function downloadReceiptExcels(
  receiptIds: number[],
  includeRawText: boolean,
  scope: ReceiptExportScope = {},
): Promise<void> {
  try {
    const { data, headers } = await api.post<Blob>(
      '/exports/receipts/excel',
      { ...(receiptIds.length ? { receipt_ids: receiptIds } : {}), ...scope, include_raw_text: includeRawText },
      { responseType: 'blob' },
    )
    const disposition = headers['content-disposition'] as string | undefined
    const filename = disposition?.match(/filename="?([^";]+)"?/i)?.[1] || 'receipt-extractions.xlsx'
    saveBlob(data, filename)
  } catch (error) {
    await rethrowReadableBlobError(error)
  }
}

export async function downloadConsolidatedPdf(
  receiptIds: number[],
  batchTitle: string | null,
  includeRawText: boolean,
): Promise<void> {
  const { data, headers } = await api.post<Blob>(
    '/exports/receipts/consolidated-pdf',
    {
      receipt_ids: receiptIds,
      batch_title: batchTitle || null,
      include_raw_text: includeRawText,
    },
    { responseType: 'blob' },
  )
  const disposition = headers['content-disposition'] as string | undefined
  const filename = disposition?.match(/filename="?([^";]+)"?/i)?.[1] || 'batch-receipt-report.pdf'
  saveBlob(data, filename)
}

export async function generateGroupedBatchPdf(
  batchId: string,
  batchTitle: string | null,
  includeRawText: boolean,
): Promise<{ blob: Blob; filename: string }> {
  const { data, headers } = await api.post<Blob>(
    '/exports/receipts/consolidated-pdf',
    {
      batch_id: batchId,
      batch_title: batchTitle || null,
      include_raw_text: includeRawText,
    },
    { responseType: 'blob' },
  )
  const disposition = headers['content-disposition'] as string | undefined
  const filename = disposition?.match(/filename="?([^";]+)"?/i)?.[1] || `receipt-batch-${batchId}.pdf`
  return { blob: data, filename }
}

export function saveConsolidatedPdf(blob: Blob, filename: string): void {
  saveBlob(blob, filename)
}

export async function listTransactions(filters: TransactionFilters): Promise<Transaction[]> {
  const { data } = await api.get<Transaction[]>('/transactions', { params: filters })
  return data
}

export async function createTransaction(payload: TransactionPayload): Promise<Transaction> {
  const { data } = await api.post<Transaction>('/transactions', payload)
  return data
}

export async function updateTransaction(id: number, payload: TransactionPayload): Promise<Transaction> {
  const { data } = await api.put<Transaction>(`/transactions/${id}`, payload)
  return data
}

export async function deleteTransaction(id: number): Promise<void> {
  await api.delete(`/transactions/${id}`)
}

export function getErrorMessage(error: unknown, fallback: string): string {
  if (axios.isAxiosError(error)) {
    const detail: unknown = error.response?.data?.detail
    if (typeof detail === 'string') return detail
    if (error.response?.status === 401 || error.response?.status === 403) {
      return 'Your session expired. Please sign in again.'
    }
    if (error.message === 'Network Error') {
      return 'Could not reach the backend. Check that the API server is running.'
    }
  }
  return error instanceof Error ? error.message : fallback
}

function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  URL.revokeObjectURL(url)
}
