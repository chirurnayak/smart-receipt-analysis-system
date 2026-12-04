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

export interface ReceiptCategory {
  id: number
  name: string
  description: string
  color: string
  created_at: string
}

export interface ReceiptFilters {
  category_id?: number
  uncategorized?: boolean
  date_from?: string
  date_to?: string
  month?: number
  year?: number
  amount_min?: string
  amount_max?: string
  merchant?: string
  product?: string
  status_filter?: string
}

export interface Transaction {
  id: number
  receipt_id: number | null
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

export interface AnalyticsSummary {
  total_amount: string
  transaction_count: number
  unique_payers: number
  payers_above_threshold: number
  average_amount: string
  highest_payment: string
  lowest_payment: string
}

export interface SmartAnalyticsReceipt {
  receipt_id: number
  receipt_title: string
  category_id: number | null
  category_name: string | null
  recorded_amount: string | number
  transaction_count: number
}

export interface SmartAnalyticsPayment {
  id: number
  receipt_id: number | null
  receipt_title: string | null
  payer_name: string | null
  transaction_id: string | null
  amount: string | number
  transaction_date: string
  payment_method: string | null
  reference_number: string | null
  duplicate_status: boolean
  created_at: string
}

export interface SmartAnalytics {
  summary: {
    recorded_amount: string | number
    transaction_count: number
    average_transaction_value: string | number | null
    possible_duplicates_excluded: number
    comparison_period_amount: string | number | null
  }
  payment_outcomes_tracked: boolean
  refunds_tracked: boolean
  payment_count: number
  payment_page: number
  payment_page_size: number
  receipts: SmartAnalyticsReceipt[]
  daily_trend: Array<{
    date: string
    recorded_amount: string | number
    transaction_count: number
  }>
  payments: SmartAnalyticsPayment[]
}

export interface PaymentMethodSummary {
  payment_method: string
  total_amount: string
  transaction_count: number
}

export interface CollectionSummary {
  date?: string
  month?: string
  total_amount: string
  transaction_count: number
}

export interface CategoryAnalytics {
  category_id: number | null
  category_name: string
  color: string
  receipt_count: number
  confirmed_receipt_count: number
  incomplete_receipt_count: number
  total_amount: string | number
  average_amount: string | number
  highest_amount: string | number
  lowest_amount: string | number
  spending_over_time: Array<{
    date: string
    total_amount: string | number
    receipt_count: number
  }>
  spending_by_week: Array<{ week: string; total_amount: string | number; receipt_count: number }>
  spending_by_month: Array<{ month: string; total_amount: string | number; receipt_count: number }>
  recent_receipts: Array<{ receipt_id: number; filename: string; amount: string | number | null }>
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

export async function listCategories(): Promise<ReceiptCategory[]> {
  const { data } = await api.get<ReceiptCategory[]>('/categories')
  return data
}

export async function createCategory(
  category: Pick<ReceiptCategory, 'name' | 'description' | 'color'>,
): Promise<ReceiptCategory> {
  const { data } = await api.post<ReceiptCategory>('/categories', category)
  return data
}

export async function updateCategory(
  id: number,
  category: Pick<ReceiptCategory, 'name' | 'description' | 'color'>,
): Promise<ReceiptCategory> {
  const { data } = await api.patch<ReceiptCategory>(`/categories/${id}`, category)
  return data
}

export async function deleteCategory(id: number): Promise<void> {
  await api.delete(`/categories/${id}`)
}

export async function assignReceiptCategory(receiptId: number, categoryId: number | null): Promise<Receipt> {
  const { data } = await api.patch<Receipt>(`/receipts/${receiptId}/category`, { category_id: categoryId })
  return data
}

export async function uploadReceipt(
  file: File,
  onProgress?: (percentage: number) => void,
): Promise<Receipt> {
  const formData = new FormData()
  formData.append('file', file)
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
): Promise<Receipt[]> {
  const formData = new FormData()
  for (const file of files) {
    formData.append('files', file)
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

export async function downloadReceiptPdfs(
  receiptIds: number[],
  includeRawText: boolean,
  scope: ReceiptExportScope = {},
): Promise<void> {
  const { data, headers } = await api.post<Blob>(
    '/exports/receipts/pdf',
    { ...(receiptIds.length ? { receipt_ids: receiptIds } : {}), ...scope, include_raw_text: includeRawText },
    { responseType: 'blob' },
  )
  const disposition = headers['content-disposition'] as string | undefined
  const filename = disposition?.match(/filename="?([^";]+)"?/i)?.[1] || 'receipt-extractions.pdf'
  saveBlob(data, filename)
}

export async function downloadReceiptExcels(
  receiptIds: number[],
  includeRawText: boolean,
  scope: ReceiptExportScope = {},
): Promise<void> {
  const { data, headers } = await api.post<Blob>(
    '/exports/receipts/excel',
    { ...(receiptIds.length ? { receipt_ids: receiptIds } : {}), ...scope, include_raw_text: includeRawText },
    { responseType: 'blob' },
  )
  const disposition = headers['content-disposition'] as string | undefined
  const filename = disposition?.match(/filename="?([^";]+)"?/i)?.[1] || 'receipt-extractions.xlsx'
  saveBlob(data, filename)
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

export async function generateBatchPdf(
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

export async function getAnalyticsSummary(
  filters: Pick<TransactionFilters, 'date_from' | 'date_to'> & { threshold?: string },
): Promise<AnalyticsSummary> {
  const { data } = await api.get<AnalyticsSummary>('/analytics/summary', { params: filters })
  return data
}

export async function getSmartAnalytics(
  filters: Pick<TransactionFilters, 'date_from' | 'date_to'> & {
    category_id?: number
    receipt_id?: number
    payment_page?: number
    payment_page_size?: number
  },
): Promise<SmartAnalytics> {
  const { data } = await api.get<SmartAnalytics>('/analytics/smart', { params: filters })
  return data
}

export async function getPaymentMethods(filters: Pick<TransactionFilters, 'date_from' | 'date_to'>): Promise<PaymentMethodSummary[]> {
  const { data } = await api.get<PaymentMethodSummary[]>('/analytics/payment-methods', { params: filters })
  return data
}

export async function getDailyCollections(filters: Pick<TransactionFilters, 'date_from' | 'date_to'>): Promise<CollectionSummary[]> {
  const { data } = await api.get<CollectionSummary[]>('/analytics/daily', { params: filters })
  return data
}

export async function getMonthlyCollections(filters: Pick<TransactionFilters, 'date_from' | 'date_to'>): Promise<CollectionSummary[]> {
  const { data } = await api.get<CollectionSummary[]>('/analytics/monthly', { params: filters })
  return data
}

export async function getCategoryAnalytics(
  filters: ReceiptFilters = {},
): Promise<CategoryAnalytics[]> {
  const { data } = await api.get<CategoryAnalytics[]>('/analytics/categories', { params: filters })
  return data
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
