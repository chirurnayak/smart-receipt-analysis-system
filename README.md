<div align="center">

# 🧾 Smart Receipt Analysis System

### Transforming Receipts into Intelligent Financial Data

**An AI-powered platform for intelligent receipt scanning, automated data extraction, expense categorization, and financial report generation.**

<br/>

![Python](https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white)
![React](https://img.shields.io/badge/React-20232A?style=for-the-badge&logo=react&logoColor=61DAFB)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?style=for-the-badge&logo=typescript&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)

![PaddleOCR](https://img.shields.io/badge/PaddleOCR-0066CC?style=for-the-badge)
![Tesseract](https://img.shields.io/badge/Tesseract_OCR-4285F4?style=for-the-badge)
![Google Gemini](https://img.shields.io/badge/Google_Gemini-8E75B2?style=for-the-badge&logo=googlegemini&logoColor=white)
![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-06B6D4?style=for-the-badge&logo=tailwindcss&logoColor=white)

<br/>

**📄 Smart Document Processing | 🤖 Artificial Intelligence | 📊 Expense Management**

</div>

---

## 📌 Project Overview

Managing physical receipts manually can be time-consuming and inefficient. Extracting financial information, organizing expenses, and maintaining records often requires significant manual effort.

The **Smart Receipt Analysis System** is an intelligent web-based application designed to automate the process of scanning receipts, extracting relevant information, categorizing expenses, and generating structured financial reports.

By combining **Optical Character Recognition (OCR)** with **AI-powered text processing**, the system extracts information from both printed and handwritten receipts, reducing manual data entry and improving expense management efficiency.

### 💡 Our Approach

Transform unstructured receipt documents into organized, searchable, and meaningful financial information through intelligent automation.

---

## ✨ Key Features

<table>
<tr>
<td width="50%">

### 📤 1. Receipt Upload & Scanning

- Upload receipt images and PDF documents.
- Support for different receipt formats.
- Process multiple receipts.
- Extract information from printed and handwritten receipts.

</td>
<td width="50%">

### 🤖 2. Intelligent OCR & AI Extraction

- OCR-based text extraction.
- Integration of multiple OCR technologies.
- AI-powered receipt understanding and field recognition.
- Automatic identification of relevant receipt information.

</td>
</tr>
<tr>
<td width="50%">

### 📋 3. Structured Data Extraction

Automatically identifies and organizes:

- Merchant / Store Name
- Transaction Date
- Invoice Number
- Item Description
- Quantity
- Unit Price
- Tax / GST
- Total Amount
- Payment Details

</td>
<td width="50%">

### 📂 4. Expense Categorization

- Automatically organizes extracted transactions.
- Category-based expense management.
- Manual transaction entry.
- Separate organization of manually added transactions.

</td>
</tr>
<tr>
<td width="50%">

### 📊 5. Dashboard & Receipt Management

- View uploaded receipts.
- Monitor extracted transactions.
- Manage receipt records.
- View categorized expenses.
- Track overall spending.

</td>
<td width="50%">

### 📑 6. Export & Report Generation

- Export extracted data into Excel format.
- Generate PDF reports.
- Maintain structured financial records.
- Simplify expense tracking and reporting.

</td>
</tr>
</table>

---

## 🛠️ Technology Stack

The project integrates modern web technologies, OCR frameworks, and AI services to deliver an intelligent document-processing solution.

| Component | Technologies |
|:---|:---|
| **Frontend** | React.js, TypeScript |
| **Styling** | Tailwind CSS |
| **Backend** | Python, FastAPI |
| **OCR Engine** | PaddleOCR, Tesseract OCR |
| **AI Integration** | Google Gemini API |
| **Database** | Project-configured database |
| **API Communication** | REST API, Axios |
| **Document Processing** | Poppler |
| **Version Control** | Git & GitHub |

---

## 🏗️ System Architecture

The application follows a frontend-backend architecture, where the frontend handles user interactions and the backend manages document processing, OCR extraction, AI integration, and data management.

### 🔄 Application Workflow

```mermaid
flowchart TD
    A([Start]) --> B[Upload / Scan Receipt]
    B --> C[Frontend Interface]
    C --> D[Backend API - FastAPI]
    D --> E[Document Processing]
    E --> F[OCR Text Extraction]
    F --> G[AI-Based Text Understanding]
    G --> H[Information Identification]
    H --> I[Data Validation & Structuring]
    I --> J[Transaction Categorization]
    J --> K[(Database Storage)]
    K --> L[Dashboard & Receipt Management]
    L --> M[Excel / PDF Export]
    M --> N([End])

    style A fill:#d1fae5,stroke:#059669,color:#065f46
    style N fill:#d1fae5,stroke:#059669,color:#065f46
    style K fill:#dbeafe,stroke:#2563eb,color:#1e40af
```

### ⚙️ Processing Pipeline

1. **Receipt Upload:** Users upload or scan receipt documents.
2. **API Communication:** Frontend sends documents to the backend through REST APIs.
3. **Document Processing:** Backend prepares uploaded images and PDF documents.
4. **OCR Extraction:** OCR engines extract text from receipt documents.
5. **AI Processing:** AI identifies and structures relevant receipt information.
6. **Data Validation:** Extracted information is validated and organized into appropriate fields.
7. **Data Storage:** Structured information is stored and displayed in the application.
8. **Report Generation:** Users manage transactions and export reports in Excel or PDF format.

---

## 📂 Project Structure

```text
Smart-Receipt-Analysis-System/
│
├── backend/
│   ├── app/
│   ├── requirements.txt
│   └── ...
│
├── webapp/
│   ├── src/
│   ├── public/
│   ├── package.json
│   └── ...
│
├── README.md
└── ...
```

*Note: The directory structure may vary depending on the latest project implementation.*

---

## ⚙️ Installation & Setup

Follow these instructions to configure and run the application locally.

### 📋 Prerequisites

Ensure that the following software is installed:

| Software | Requirement |
|:---|:---|
| Python | 3.10+ |
| Node.js | Latest LTS recommended |
| npm | Included with Node.js |
| Git | Latest version |
| Poppler | Required for PDF processing |
| Google Gemini API | API key for Gemini-powered extraction |

### 1️⃣ Clone the Repository

```bash
git clone <YOUR_GITHUB_REPOSITORY_URL>
```

Navigate to the project directory:

```bash
cd Smart-Receipt-Analysis-System
```

### 2️⃣ Backend Setup

Navigate to the backend directory:

```bash
cd backend
```

Create a virtual environment:

```bash
python -m venv venv
```

Activate the environment.

**Windows:**

```bash
venv\Scripts\activate
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Configure the required environment variables and API keys in your environment configuration file.

**Start the backend server:**

```bash
uvicorn app.main:app --reload
```

🚀 **Backend API Documentation:**

```text
http://127.0.0.1:8000/docs
```

### 3️⃣ Frontend Setup

Open another terminal and navigate to the frontend directory:

```bash
cd webapp
```

Install dependencies:

```bash
npm install
```

**Start the development server:**

```bash
npm run dev
```

🌐 Open the application in your browser using the local URL displayed in the terminal.

---

## 🔐 Environment Configuration

Configure the necessary environment variables before running the application.

**Example:**

```env
GEMINI_API_KEY=your_gemini_api_key
```

### 🔒 Security Guidelines

- Never commit API keys or passwords to GitHub.
- Add `.env` files to `.gitignore`.
- Use environment variables for sensitive configurations.
- Keep credentials secure and never expose them in frontend code.

---

## 📊 Expected Output

The system transforms unstructured receipt information into organized financial data.

### 📥 Input

- Receipt images (`JPG`, `JPEG`, `PNG`)
- PDF receipts

### 📤 Output

- Extracted receipt information
- Structured transaction records
- Categorized expenses
- Excel spreadsheets
- PDF reports

**From physical receipts to structured digital records — all through one intelligent platform.**

---

## 🎯 Project Objectives

1. Automate receipt scanning and information extraction.
2. Reduce manual financial data entry.
3. Improve the accuracy of receipt data processing.
4. Support both printed and handwritten receipts.
5. Organize financial transactions into structured categories.
6. Generate downloadable Excel and PDF reports.
7. Provide an accessible and user-friendly expense management platform.

---

## 🚀 Future Enhancements

We aim to expand the system with additional intelligent features and improved document-processing capabilities.

- 🌐 Multilingual receipt recognition.
- ✍️ Improved handwritten text recognition.
- 📈 Advanced expense analytics and visualizations.
- 🧠 Enhanced AI-based expense categorization.
- ☁️ Cloud-based receipt storage.
- 📱 Mobile application integration.
- 🔮 Advanced financial insights and spending predictions.

---

## 👨‍💻 Contributors

This project is developed collaboratively as part of an academic mini-project.

| Project Details | Description |
|:---|:---|
| **Project Name** | Smart Receipt Analysis System |
| **Project Type** | Academic Mini Project |
| **Domain** | Artificial Intelligence |
| **Technologies** | OCR, Machine Learning, Full-Stack Web Development |

---

## 📄 License

This project is developed for academic and educational purposes.

---

<div align="center">

### ⭐ Smart Receipt Analysis System

**Making Receipt Management Smarter with AI & Automation.**

If you find this project interesting, consider giving the repository a ⭐ star!

</div>
