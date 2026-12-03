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

On startup, the backend creates missing tables and applies additive SQLite schema
upgrades for receipt categories, batches, and the per-user Gemini OCR preference.
Existing receipt and user data is preserved.

EasyOCR is configured for Kannada (`kn`) and English (`en`). Its reader is initialized
once per backend process and reused. It is the primary printed-text engine for English
receipts; Kannada and mixed-language receipts use Tesseract's verified `eng+kan`
language combination first. EasyOCR downloads its detector/recognizer weights on first
use and caches them under `~/.EasyOCR/model` (or `EASYOCR_MODULE_PATH`). PDF OCR also requires Poppler.
`POPPLER_PATH` is read by
the backend and passed to `pdf2image` for both PDF page inspection and rendering. The
Set `POPPLER_PATH` in `.env` if Poppler is not on `PATH`. The directory must contain
`pdftoppm.exe` and `pdfinfo.exe`; leaving the setting empty uses the executables on
`PATH`.

Install Tesseract from
https://github.com/tesseract-ocr/tesseract and ensure `tesseract.exe` is on `PATH`.
English (`eng`) and Kannada (`kan`) trained data are required for Kannada and mixed
receipts; the Kannada route requests both language models so English labels and values
remain recognizable. Tesseract compares original grayscale and Otsu-thresholded images
using word confidence, retaining the stronger result. EasyOCR uses bounded upscaling for
small images and Kannada/mixed-language input, with contrast enhancement only for
low-contrast images.
PaddleOCR remains a later local fallback and uses its Kannada model when available.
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

Cloud OCR is disabled by default. An authenticated user can enable or disable the
persistent preference in the upload workspace; when enabled, receipt documents are
sent to Google's Gemini API automatically for processing. The preference is stored
on the user's account. When disabled, processing uses the local OCR engines only.
Google API quotas and applicable pricing/data policies may apply.

For printed English receipts, EasyOCR runs first; for Kannada and mixed receipts,
Tesseract (`eng+kan`) runs first. An empty or low-confidence result triggers Gemini
first when the user's preference is enabled. If Gemini is disabled or fails, the other
supported local engine is tried, followed by PaddleOCR when neither provides confident
usable text. Paddle output without a comparable confidence score does not replace a
measured stronger result. English handwriting templates use TrOCR first; TrOCR does not
support Kannada handwriting. Local OCR remains available when Gemini is unconfigured
or unavailable. Raw OCR text is retained as recognized and is not translated or
transliterated. Gemini credentials remain in `backend/.env`; they are not sent to the
frontend.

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
- `PATCH /api/v1/users/me` (update the cloud OCR preference)
- `POST /api/v1/receipts`
- `POST /api/v1/receipts/bulk`
- `GET /api/v1/receipts/batches`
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
- `POST /api/v1/ocr/batches/{batch_id}`
- `GET /api/v1/ocr/batches/{batch_id}`
- `GET /api/v1/ocr/{receipt_id}/extraction`
- `PUT /api/v1/ocr/{receipt_id}/extraction`
- `GET /api/v1/analytics/summary`
- `GET /api/v1/analytics/smart`
- `GET /api/v1/analytics/daily`
- `GET /api/v1/analytics/monthly`
- `GET /api/v1/analytics/payment-methods`
- `GET /api/v1/analytics/categories`
- `POST /api/v1/exports/receipts/pdf`
- `POST /api/v1/exports/receipts/consolidated-pdf`
- `POST /api/v1/exports/receipts/excel`

The smart analytics endpoint filters receipt-linked transaction records by date,
category, and receipt. It excludes transactions flagged as possible duplicates from
financial totals and returns those records separately. Payment outcomes and refunds
are not stored by the current transaction schema, so the endpoint reports that
limitation rather than estimating revenue or payment statuses.

All protected routes require `Authorization: Bearer <access_token>`.
OCR templates, uploaded receipts, reviewed extractions, batch results, and receipt
PDF exports are scoped to the authenticated account. Bulk upload creates one ordered
batch with a combined source PDF. The OCR engine is selected by requested language and
document type. The authenticated user's preference controls whether Gemini is tried
after an empty or low-confidence primary result; normal users do not choose an engine
per upload.
Batch processing keeps each receipt separate. The consolidated PDF includes receipt
details and source pages, without calculating a batch-wide transaction total. Excel
export remains available for structured receipt data.

Run the frontend separately from `web-app`:

```powershell
cd ..\web-app
npm.cmd install
$env:VITE_API_BASE_URL = "http://127.0.0.1:8001/api/v1"
npm.cmd run dev
```

The web upload workspace accepts multiple image/PDF files in one ordered batch,
previews them together, and allows files to be removed before processing. It displays
unified progress, restores saved batches, and provides one consolidated PDF download.
Users can enable or disable the persistent Gemini cloud OCR preference; when disabled,
the backend uses local OCR. The Camera control uses the browser's image-capture input
(`capture="environment"`); mobile browser/device permissions apply.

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
