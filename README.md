# Employee Data Analytics Dashboard

This project is a full-stack web application for ingesting employee datasets (CSV/JSON), running an OOP-based ETL pipeline, detecting anomalies (z-score), and visualizing HR analytics with interactive drill-down.

SRS (EmployeeDataAnalyticsDashboard): includes upload, data pipeline processing, REST APIs, interactive dashboard charts/filters, drill-down tables, and CSV export.

## Tech Stack

- Backend: Python + FastAPI
- Database: SQLite (local dev). Configure PostgreSQL in `DATABASE_URL` for production.
- ORM: SQLAlchemy
- Frontend: React (Vite) + Chart.js

## Project Structure

- `backend/` - FastAPI backend (`/upload`, `/employees`, `/analytics/*`, `/export`)
- `frontend/` - React dashboard UI

## Prerequisites

- Python 3.10+
- Node.js 18+

## Local Setup

### 1) Backend

1. Open a terminal in `backend/`
2. Create environment file:
   - Copy `backend/.env.example` to `backend/.env`
3. Install dependencies:
   - `pip install -r requirements.txt`
4. Start the API server:
   - `uvicorn app.main:app --port 8000`

Backend runs at: `http://127.0.0.1:8000`

### 2) Frontend

1. Open a terminal in `frontend/`
2. Create environment file:
   - Copy `frontend/.env.example` to `frontend/.env`
3. Install dependencies:
   - `npm install`
4. Start the UI:
   - `npm run dev`

Frontend runs at: `http://localhost:5173`

## How to Use (User Manual)

1. Open the frontend in your browser.
2. Upload a dataset using **Upload & Process** (CSV or JSON).
   - The UI sends the file contents to the backend and triggers ingestion + transformation + anomaly detection.
3. Use the **Filters** panel:
   - Department (comma-separated)
   - Location
   - Job Role
   - Gender
   - Hire date range (`from` / `to`)
   - Salary min/max
   - Attrition (`Yes/No`)
4. Explore charts:
   - **Bar**: employees by department
   - **Donut**: gender distribution
   - **Line**: hiring trend over time (by month)
   - **Scatter**: salary vs performance (outliers highlighted via z-score)
5. Drill-down:
   - Click a bar segment (department) or donut segment (gender).
   - The employee table updates immediately with pagination and sorting.
6. Export:
   - Click **Export CSV** to download the currently filtered view.

## Data Schema (Required Input Fields)

Each employee record must include:

- `employee_id` (string)
- `name` (string)
- `department` (string)
- `job_role` (string)
- `hire_date` (date)
- `salary` (number, annual salary in USD)
- `location` (string)
- `gender` (string; accepted values are normalized to `Male`/`Female`)
- `performance_score` (number; accepted 0.0 to 5.0 is recommended)
- `attrition` (boolean; true/false or equivalents like 1/0, yes/no)

Derived fields added by the pipeline:

- `tenure_years` from `hire_date`
- `salary_band` from `salary` (`Low`/`Mid`/`High`)

## Upload Format

### CSV

Upload a CSV file with a header row containing the required fields (case-insensitive match).

Example header:

`employee_id,name,department,job_role,hire_date,salary,location,gender,performance_score,attrition`

### JSON

Upload a JSON array of employee objects:

```json
[
  {
    "employee_id": "E001",
    "name": "Alice Johnson",
    "department": "Sales",
    "job_role": "Sales Executive",
    "hire_date": "2022-01-15",
    "salary": 85000,
    "location": "Remote",
    "gender": "Female",
    "performance_score": 4.3,
    "attrition": false
  }
]
```

## REST API Endpoints (Main)

- `GET /health` - health check
- `POST /upload` - ingest a dataset file (used by the UI)
- `GET /employees` - list employees with filters + pagination
- `GET /employees/{id}` - get a single employee by `employee_id`
- `GET /analytics/summary` - summary metrics for filters
- `GET /analytics/trends` - hiring trend over time (month buckets)
- `GET /analytics/anomalies` - anomaly records flagged by z-score
- `GET /analytics/distribution` - aggregation by dimension (department, gender, etc.)
- `GET /export` - export filtered employees as CSV

## Authentication (Optional)

By default, authentication is disabled (`ENABLE_AUTH=false`) so you can use the dashboard immediately.

If you enable auth:

1. Set `ENABLE_AUTH=true` in `backend/.env`
2. Set `ADMIN_USERNAME` / `ADMIN_PASSWORD`
3. The frontend will show a login screen.

## Notes / Limitations

- Local dev uses SQLite and can handle datasets up to the configured `UPLOAD_MAX_BYTES` (default: 50MB).
- Anomaly detection uses z-score thresholding for `salary`, `tenure_years`, and `performance_score`.

