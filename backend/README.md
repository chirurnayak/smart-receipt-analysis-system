# Backend

FastAPI backend for authenticated receipt uploads, OCR extraction, transaction management,
user-defined receipt categories, payment analytics, and Excel/PDF exports.

## Project structure

```text
backend/
  app/
    routes/
    services/
    auth.py
    database.py
    main.py
    models.py
    schemas.py
  tests/
  uploads/
  requirements.txt
```

## Setup on Windows

Python 3.11 or newer is recommended.

```powershell
cd backend
.\venv\Scripts\Activate.ps1
python -m pip install paddlepaddle==3.3.0 --index-url https://www.paddlepaddle.org.cn/packages/stable/cpu/
python -m pip install -r requirements.txt --extra-index-url https://download.pytorch.org/whl/cpu
Copy-Item .env.example .env
```

Set `JWT_SECRET_KEY` in `.env` to a long random value. SQLite is the default database.
The FastAPI application loads `backend/.env` automatically. Set `CORS_ORIGINS` to a
comma-separated list of frontend origins; the example includes `http://127.0.0.1:5173`.
Use the actual origin shown by Vite if it selects another port.

On startup, the backend creates missing tables and applies a non-destructive SQLite
upgrade that adds the nullable `receipts.category_id` column and its index. Existing
receipt rows are preserved and remain uncategorized until assigned.

Install Tesseract OCR from https://github.com/tesseract-ocr/tesseract and ensure
`tesseract.exe` is on `PATH`. English and Kannada Tesseract language data are required
for printed text recognition. PDF OCR also requires Poppler. `POPPLER_PATH` is read by
the backend and passed to `pdf2image` for both PDF page inspection and rendering. The
`.env.example` uses the local development installation path; change it in `.env` if
Poppler is installed elsewhere. The directory must contain `pdftoppm.exe` and
`pdfinfo.exe`. Leaving the setting empty uses the executables on `PATH`.

PaddleOCR and TrOCR download their pretrained models on first use. The default
PaddleOCR PP-OCRv6 models do not provide Kannada recognition. Its `lang="ka"` mapping
selects the legacy `PP-OCRv3_mobile_det` / `ka_PP-OCRv3_mobile_rec` models for printed
text; this is not Kannada handwriting recognition. Tesseract also has Kannada printed
text data. No ready-to-use local Kannada handwriting line-recognition model was
verified, so Kannada handwriting needs a separately trained or fine-tuned model and
labeled data. The `microsoft/trocr-base-handwritten` checkpoint is for English
single-line handwriting, not Kannada.

On this Windows CPU setup, PaddleOCR inference is verified with PaddleX's default
MKL-DNN path disabled. Set this before starting Python or the backend process:

```powershell
$env:PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT = "False"
```

### Gemini visual extraction (optional)

Gemini uses the Google Gen AI Python SDK and the `gemini-3.8-flash` model for visual
document understanding and structured field/item extraction. To enable it, place a
Google Gemini API key in `backend/.env` as `GEMINI_API_KEY=...`; the key is read from
that file only and is never sent to or stored by the React frontend. Do not commit the
`.env` file. Restart the backend after changing the setting.

Gemini is the default selected engine in the receipt review screen, but each scan
requires the user to check the Google-processing consent box; without consent the
backend rejects the request without sending the document. The original image or PDF and the selected
template's field definitions, descriptions, and synonyms are sent to Google's API
only for that consented scan. Google API quotas and applicable pricing/data policies
may apply. Leave Gemini unselected to use local OCR only.

When Gemini is unavailable, rate-limited, times out, or returns invalid data, the
backend reports a sanitized warning and falls back to local OCR: PaddleOCR first,
then Tesseract; TrOCR is attempted after those return no text for a document type
labelled as handwriting/notes and only for English or English+Kannada input. Gemini
results are still marked for user review before saving. Local Kannada handwriting
recognition is not provided by the configured engines.

Verify the OCR dependencies and local model caches from this directory:

```powershell
python scripts\verify_ocr_environment.py
```

If Tesseract is not on `PATH`, or you need to verify a Poppler installation separately,
provide their executable/directory explicitly:

```powershell
python scripts\verify_ocr_environment.py `
  --tesseract-cmd "C:\Program Files\Tesseract-OCR\tesseract.exe" `
  --poppler-path "C:\path\to\poppler\Library\bin"
```

## Run

```powershell
.\venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8001
```

Swagger is available at `http://127.0.0.1:8001/docs`.

## Tests

```powershell
pytest -q
```

## API overview

- `POST /api/v1/auth/register`
- `POST /api/v1/auth/login`
- `GET /api/v1/users/me`
- `POST /api/v1/receipts`
- `POST /api/v1/receipts/bulk`
- `GET /api/v1/receipts` (category, date/month/year, amount, merchant/product, and OCR-status filters)
- `PATCH /api/v1/receipts/{receipt_id}/category`
- `GET /api/v1/receipts/{receipt_id}`
- `GET /api/v1/receipts/{receipt_id}/preview`
- `GET /api/v1/receipts/{receipt_id}/download`
- `DELETE /api/v1/receipts/{receipt_id}`
- `GET /api/v1/categories`
- `POST /api/v1/categories`
- `PATCH /api/v1/categories/{category_id}`
- `DELETE /api/v1/categories/{category_id}`
- `POST /api/v1/transactions`
- `GET /api/v1/transactions`
- `GET /api/v1/transactions/{transaction_id}`
- `PUT /api/v1/transactions/{transaction_id}`
- `DELETE /api/v1/transactions/{transaction_id}`
- `GET /api/v1/ocr/templates`
- `POST /api/v1/ocr/templates`
- `PUT /api/v1/ocr/templates/{template_id}`
- `DELETE /api/v1/ocr/templates/{template_id}`
- `POST /api/v1/ocr/{receipt_id}`
- `GET /api/v1/ocr/{receipt_id}/extraction`
- `PUT /api/v1/ocr/{receipt_id}/extraction`
- `GET /api/v1/analytics/summary`
- `GET /api/v1/analytics/smart`
- `GET /api/v1/analytics/daily`
- `GET /api/v1/analytics/monthly`
- `GET /api/v1/analytics/payment-methods`
- `GET /api/v1/analytics/categories`
- `POST /api/v1/exports/receipts/pdf`
- `POST /api/v1/exports/receipts/excel`

The smart analytics endpoint filters receipt-linked transaction records by date,
category, and receipt. It excludes transactions flagged as possible duplicates from
financial totals and returns those records separately. Payment outcomes and refunds
are not stored by the current transaction schema, so the endpoint reports that
limitation rather than estimating revenue or payment statuses.

All protected routes require `Authorization: Bearer <access_token>`.
OCR templates, uploaded receipts, reviewed extractions, and receipt PDF exports are
scoped to the authenticated account. Run OCR with `engine=gemini` and `consent=true`
only after the user has explicitly consented, or select `tesseract`, `paddle`, or
`trocr` for local processing. `language` accepts `eng`, `kan`, or `eng+kan`. TrOCR is
for English handwriting only. Save reviewed field/item corrections through the
extraction `PUT` route before using receipt PDF export. Its request accepts
`receipt_ids` and the optional `include_raw_text` flag; every selected receipt must
have a saved extraction.

Run the frontend separately from `web-app`:

```powershell
cd ..\web-app
npm.cmd install
$env:VITE_API_BASE_URL = "http://127.0.0.1:8001/api/v1"
npm.cmd run dev
```

The web upload workspace accepts multiple image/PDF files, previews and de-duplicates
the selection, and uploads/processes up to two documents concurrently. Each document
has independent status and retry. The Camera control uses the browser's image-capture
input (`capture="environment"`); mobile browser/device permissions apply. Captured
images join the same queue. When Gemini is selected, users must explicitly consent
before the browser sends any queued receipt to the backend for cloud processing;
choosing a local OCR engine keeps processing on the configured local pipeline.

Categories are account-owned. Deleting one only clears its assignment; it never
deletes receipts. Category analytics count the latest saved transaction per receipt
to avoid duplicate receipt totals and report receipts without a confirmed amount as
incomplete rather than treating them as zero. Category receipt PDF/Excel reports can
be filtered by category or by selected receipt IDs, and require reviewed/saved OCR
extractions. The Excel receipt report separates item rows and includes a category
summary.

Example registration:

```powershell
$body = @{ name = "Alice"; email = "alice@example.com"; password = "secret123" } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8001/api/v1/auth/register" -ContentType "application/json" -Body $body
```
