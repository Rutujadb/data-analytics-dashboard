import { useEffect, useMemo, useState } from 'react'
import { Bar, Pie, Line, Scatter } from 'react-chartjs-2'
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  PointElement,
  BarElement,
  ArcElement,
  LineElement,
  Tooltip,
  Legend,
  ScatterController,
} from 'chart.js'

import './App.css'

ChartJS.register(
  CategoryScale,
  LinearScale,
  PointElement,
  BarElement,
  ArcElement,
  LineElement,
  Tooltip,
  Legend,
  ScatterController,
)

type Summary = {
  dataset_id: number
  total_employees: number
  average_salary: number
  average_tenure_years: number
  attrition_rate: number
}

type TrendPoint = { month: string; total_employees: number; attrition_rate: number }
type TrendsResponse = { dataset_id: number; points: TrendPoint[]; department_series?: any[] | null }

type DistributionPoint = { label: string; value: number }
type DistributionResponse = { dataset_id: number; dimension: string; stat: string; points: DistributionPoint[] }

type Employee = {
  id: number
  dataset_id: number
  employee_id: string
  name: string
  department: string
  job_role: string
  hire_date: string
  salary: number
  location: string
  gender: string
  performance_score: number
  attrition: boolean
  tenure_years: number
  salary_band: string
}

type EmployeeListResponse = {
  dataset_id: number
  total_count: number
  page: number
  page_size: number
  items: Employee[]
}

type AnomalyOut = {
  id: number
  dataset_id: number
  employee_id: string
  name: string
  department: string
  job_role: string
  metric: 'salary' | 'tenure' | 'performance'
  z_score: number
  is_anomaly: boolean
  salary: number
  tenure_years: number
  performance_score: number
  attrition: boolean
}

type AnomaliesResponse = { dataset_id: number; anomalies: AnomalyOut[] }

const API_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'
const ENABLE_AUTH = (import.meta.env.VITE_ENABLE_AUTH ?? 'false') === 'true'

const TOKEN_KEY = 'employee_analytics_token'

function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

function authHeaders(): HeadersInit {
  if (!ENABLE_AUTH) return {}
  const token = getToken()
  if (!token) return {}
  return { Authorization: `Bearer ${token}` }
}

function buildParams(filters: FiltersState, extra?: Record<string, any>) {
  const params: Record<string, any> = { ...extra }
  if (filters.department.trim()) params.department = filters.department
  if (filters.location.trim()) params.location = filters.location
  if (filters.job_role.trim()) params.job_role = filters.job_role
  if (filters.gender) params.gender = filters.gender
  if (filters.start_date) params.start_date = filters.start_date
  if (filters.end_date) params.end_date = filters.end_date
  if (filters.salary_min !== '') params.salary_min = Number(filters.salary_min)
  if (filters.salary_max !== '') params.salary_max = Number(filters.salary_max)
  if (filters.attrition !== '') params.attrition = filters.attrition === 'true'
  return params
}

type FiltersState = {
  department: string
  location: string
  job_role: string
  gender: '' | 'Male' | 'Female'
  start_date: string
  end_date: string
  salary_min: string | ''
  salary_max: string | ''
  attrition: '' | 'true' | 'false'
}

function emptyFilters(): FiltersState {
  return {
    department: '',
    location: '',
    job_role: '',
    gender: '',
    start_date: '',
    end_date: '',
    salary_min: '',
    salary_max: '',
    attrition: '',
  }
}

async function apiGet<T>(path: string, params: Record<string, any> = {}): Promise<T> {
  const url = new URL(API_URL + path)
  Object.entries(params).forEach(([k, v]) => {
    if (v === undefined || v === null || v === '') return
    url.searchParams.set(k, String(v))
  })

  const res = await fetch(url.toString(), { headers: { ...authHeaders() } })
  if (!res.ok) {
    const text = await res.text()
    throw new Error(text || `GET ${path} failed`)
  }
  return (await res.json()) as T
}

async function apiPostUpload(file: File): Promise<any> {
  const fileToBase64 = (f: File) =>
    new Promise<string>((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = () => {
        // Data URL: data:<mime>;base64,<payload>
        const result = String(reader.result ?? '')
        const payload = result.split(',')[1] ?? ''
        resolve(payload)
      }
      reader.onerror = () => reject(new Error('Failed to read file'))
      reader.readAsDataURL(f)
    })

  const content_b64 = await fileToBase64(file)
  const res = await fetch(API_URL + '/upload', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ filename: file.name, content_b64 }),
  })
  if (!res.ok) {
    const text = await res.text()
    throw new Error(text || 'Upload failed')
  }
  return await res.json()
}

async function apiLogin(username: string, password: string) {
  const res = await fetch(API_URL + '/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ username, password }),
  })
  if (!res.ok) {
    const text = await res.text()
    throw new Error(text || 'Login failed')
  }
  return (await res.json()) as { access_token: string; token_type: string }
}

function formatMoney(n: number) {
  if (!Number.isFinite(n)) return '0'
  return n.toLocaleString(undefined, { style: 'currency', currency: 'USD', maximumFractionDigits: 0 })
}

function formatPercentFraction(f: number) {
  if (!Number.isFinite(f)) return '0%'
  return `${(f * 100).toFixed(1)}%`
}

export default function App() {
  const [filters, setFilters] = useState<FiltersState>(() => emptyFilters())
  const [summary, setSummary] = useState<Summary | null>(null)
  const [trends, setTrends] = useState<TrendsResponse | null>(null)
  const [departmentDist, setDepartmentDist] = useState<DistributionResponse | null>(null)
  const [genderDist, setGenderDist] = useState<DistributionResponse | null>(null)
  const [anomalies, setAnomalies] = useState<AnomaliesResponse | null>(null)

  const [table, setTable] = useState<EmployeeListResponse | null>(null)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(25)
  const [sortBy, setSortBy] = useState<'hire_date' | 'salary' | 'performance_score'>('hire_date')
  const [sortOrder, setSortOrder] = useState<'asc' | 'desc'>('desc')

  const [scatterRows, setScatterRows] = useState<Employee[]>([])

  const [uploadFile, setUploadFile] = useState<File | null>(null)
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Auth UI (optional)
  const [isLoggedIn, setIsLoggedIn] = useState(!ENABLE_AUTH || !!getToken())
  const [loginUsername, setLoginUsername] = useState('admin')
  const [loginPassword, setLoginPassword] = useState('admin')
  const [loginError, setLoginError] = useState<string | null>(null)

  const anomaliesByEmployeeId = useMemo(() => {
    const set = new Set<string>()
    anomalies?.anomalies?.forEach((a) => {
      if (a.is_anomaly) set.add(a.employee_id)
    })
    return set
  }, [anomalies])

  const scatterNormal = useMemo(() => {
    const points = scatterRows.filter((e) => !anomaliesByEmployeeId.has(e.employee_id))
    return points.map((e) => ({ x: e.salary, y: e.performance_score }))
  }, [scatterRows, anomaliesByEmployeeId])

  const scatterOutliers = useMemo(() => {
    const points = scatterRows.filter((e) => anomaliesByEmployeeId.has(e.employee_id))
    return points.map((e) => ({ x: e.salary, y: e.performance_score }))
  }, [scatterRows, anomaliesByEmployeeId])

  const barChart = useMemo(() => {
    const labels = departmentDist?.points?.map((p) => p.label) ?? []
    const values = departmentDist?.points?.map((p) => p.value) ?? []
    return {
      labels,
      datasets: [
        {
          label: 'Employees',
          data: values,
          backgroundColor: 'rgba(170, 59, 255, 0.35)',
          borderColor: 'rgba(170, 59, 255, 0.9)',
          borderWidth: 1,
        },
      ],
    }
  }, [departmentDist])

  const pieChart = useMemo(() => {
    const labels = genderDist?.points?.map((p) => p.label) ?? []
    const values = genderDist?.points?.map((p) => p.value) ?? []
    const colors = ['rgba(170, 59, 255, 0.6)', 'rgba(16, 185, 129, 0.55)', 'rgba(59, 130, 246, 0.55)']
    return {
      labels,
      datasets: [
        {
          label: 'Gender distribution',
          data: values,
          backgroundColor: labels.map((_, idx) => colors[idx % colors.length]),
        },
      ],
    }
  }, [genderDist])

  const lineChart = useMemo(() => {
    const points = trends?.points ?? []
    const labels = points.map((p) => p.month)
    return {
      labels,
      datasets: [
        {
          label: 'Total employees',
          data: points.map((p) => p.total_employees),
          borderColor: 'rgba(170, 59, 255, 0.95)',
          backgroundColor: 'rgba(170, 59, 255, 0.15)',
          tension: 0.3,
        },
        {
          label: 'Attrition rate',
          data: points.map((p) => Math.round(p.attrition_rate * 1000) / 10),
          borderColor: 'rgba(16, 185, 129, 0.95)',
          backgroundColor: 'rgba(16, 185, 129, 0.15)',
          tension: 0.3,
        },
      ],
    }
  }, [trends])

  const scatterChart = useMemo(() => {
    return {
      datasets: [
        {
          label: 'Employees (in range)',
          data: scatterNormal as any,
          showLine: false,
          backgroundColor: 'rgba(59, 130, 246, 0.45)',
          pointRadius: 3,
        },
        {
          label: 'Outliers',
          data: scatterOutliers as any,
          showLine: false,
          backgroundColor: 'rgba(245, 158, 11, 0.9)',
          pointRadius: 6,
        },
      ],
    }
  }, [scatterNormal, scatterOutliers])

  async function refreshAnalytics() {
    setError(null)
    const params = buildParams(filters)
    const [s, t, dDept, dGender, a] = await Promise.all([
      apiGet<Summary>('/analytics/summary', params),
      apiGet<TrendsResponse>('/analytics/trends', { ...params, by: 'total' }),
      apiGet<DistributionResponse>('/analytics/distribution', { ...params, dimension: 'department', stat: 'count' }),
      apiGet<DistributionResponse>('/analytics/distribution', { ...params, dimension: 'gender', stat: 'count' }),
      apiGet<AnomaliesResponse>('/analytics/anomalies', params),
    ])
    setSummary(s)
    setTrends(t)
    setDepartmentDist(dDept)
    setGenderDist(dGender)
    setAnomalies(a)
  }

  async function refreshTable() {
    setError(null)
    const params = buildParams(filters, {
      page,
      page_size: pageSize,
      sort_by: sortBy,
      sort_order: sortOrder,
    })
    const res = await apiGet<EmployeeListResponse>('/employees', params)
    setTable(res)
  }

  async function refreshScatterSample() {
    const params = buildParams(filters, { page: 1, page_size: 500, sort_by: 'salary', sort_order: 'desc' })
    const res = await apiGet<EmployeeListResponse>('/employees', params)
    setScatterRows(res.items)
  }

  useEffect(() => {
    if (!isLoggedIn) return
    refreshAnalytics().catch((e) => setError(String(e.message ?? e)))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filters, isLoggedIn])

  useEffect(() => {
    if (!isLoggedIn) return
    refreshTable().catch((e) => setError(String(e.message ?? e)))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filters, page, pageSize, sortBy, sortOrder, isLoggedIn])

  useEffect(() => {
    if (!isLoggedIn) return
    refreshScatterSample().catch((e) => setError(String(e.message ?? e)))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filters, isLoggedIn])

  async function onUpload() {
    if (!uploadFile) return
    setUploading(true)
    setError(null)
    try {
      await apiPostUpload(uploadFile)
      setUploadFile(null)
      setPage(1)
      await refreshAnalytics()
      await refreshTable()
      await refreshScatterSample()
    } catch (e: any) {
      setError(String(e?.message ?? e))
    } finally {
      setUploading(false)
    }
  }

  async function onLoginSubmit() {
    setLoginError(null)
    try {
      const tokenResp = await apiLogin(loginUsername, loginPassword)
      localStorage.setItem(TOKEN_KEY, tokenResp.access_token)
      setIsLoggedIn(true)
      setLoginPassword('')
    } catch (e: any) {
      setLoginError(String(e?.message ?? e))
    }
  }

  function onBarClick(index: number) {
    const label = barChart.labels?.[index]
    if (!label) return
    setFilters((prev) => ({ ...prev, department: label }))
    setPage(1)
  }

  function onPieClick(index: number) {
    const label = pieChart.labels?.[index]
    if (!label) return
    if (label === 'Male' || label === 'Female') {
      setFilters((prev) => ({ ...prev, gender: label }))
    } else {
      setFilters((prev) => ({ ...prev, gender: '' }))
    }
    setPage(1)
  }

  async function onExportCsv() {
    setError(null)
    const params = buildParams(filters)
    const url = new URL(API_URL + '/export')
    Object.entries(params).forEach(([k, v]) => {
      if (v === undefined || v === null || v === '') return
      url.searchParams.set(k, String(v))
    })
    const res = await fetch(url.toString(), { headers: { ...authHeaders() } })
    if (!res.ok) {
      const text = await res.text()
      setError(text || 'Export failed')
      return
    }
    const blob = await res.blob()
    const disposition = res.headers.get('Content-Disposition')
    const filenameMatch = disposition?.match(/filename="([^"]+)"/)
    const filename = filenameMatch?.[1] ?? 'employees_export.csv'

    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = filename
    link.click()
    URL.revokeObjectURL(link.href)
  }

  if (ENABLE_AUTH && !isLoggedIn) {
    return (
      <div className="page">
        <h1>Employee Data Analytics Dashboard</h1>
        <div className="card">
          <h2>Login</h2>
          {loginError ? <div className="error">{loginError}</div> : null}
          <div className="row">
            <label>Username</label>
            <input value={loginUsername} onChange={(e) => setLoginUsername(e.target.value)} />
          </div>
          <div className="row">
            <label>Password</label>
            <input type="password" value={loginPassword} onChange={(e) => setLoginPassword(e.target.value)} />
          </div>
          <button className="primary" onClick={onLoginSubmit}>
            Sign in
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="page">
      <header className="header">
        <div>
          <h1>Employee Data Analytics Dashboard</h1>
          <p className="subtitle">Upload data (CSV/JSON), explore analytics, and drill down into employee records.</p>
        </div>
        <div className="upload">
          <input
            className="file"
            type="file"
            accept=".csv,.json"
            onChange={(e) => setUploadFile(e.target.files?.[0] ?? null)}
          />
          <button className="primary" disabled={uploading || !uploadFile} onClick={onUpload}>
            {uploading ? 'Uploading...' : 'Upload & Process'}
          </button>
          <button className="ghost" onClick={onExportCsv} disabled={!table}>
            Export CSV
          </button>
        </div>
      </header>

      {error ? <div className="error">{error}</div> : null}

      <section className="grid">
        <div className="card">
          <h2>Filters</h2>

          <div className="filters">
            <div className="row">
              <label>Department (comma-separated)</label>
              <input
                value={filters.department}
                onChange={(e) => setFilters((p) => ({ ...p, department: e.target.value }))}
                placeholder="e.g., Sales, Engineering"
              />
            </div>

            <div className="row">
              <label>Location</label>
              <input
                value={filters.location}
                onChange={(e) => setFilters((p) => ({ ...p, location: e.target.value }))}
                placeholder="e.g., Remote"
              />
            </div>

            <div className="row">
              <label>Job Role</label>
              <input
                value={filters.job_role}
                onChange={(e) => setFilters((p) => ({ ...p, job_role: e.target.value }))}
                placeholder="e.g., Data Scientist"
              />
            </div>

            <div className="row">
              <label>Gender</label>
              <select value={filters.gender} onChange={(e) => setFilters((p) => ({ ...p, gender: e.target.value as any }))}>
                <option value="">All</option>
                <option value="Male">Male</option>
                <option value="Female">Female</option>
              </select>
            </div>

            <div className="row">
              <label>Hire Date (from)</label>
              <input type="date" value={filters.start_date} onChange={(e) => setFilters((p) => ({ ...p, start_date: e.target.value }))} />
            </div>

            <div className="row">
              <label>Hire Date (to)</label>
              <input type="date" value={filters.end_date} onChange={(e) => setFilters((p) => ({ ...p, end_date: e.target.value }))} />
            </div>

            <div className="row">
              <label>Salary Min</label>
              <input value={filters.salary_min} onChange={(e) => setFilters((p) => ({ ...p, salary_min: e.target.value }))} placeholder="e.g., 60000" />
            </div>

            <div className="row">
              <label>Salary Max</label>
              <input value={filters.salary_max} onChange={(e) => setFilters((p) => ({ ...p, salary_max: e.target.value }))} placeholder="e.g., 120000" />
            </div>

            <div className="row">
              <label>Attrition</label>
              <select value={filters.attrition} onChange={(e) => setFilters((p) => ({ ...p, attrition: e.target.value as any }))}>
                <option value="">All</option>
                <option value="false">Not Attrited</option>
                <option value="true">Attrited</option>
              </select>
            </div>
          </div>

          <div className="filter-actions">
            <button className="ghost" onClick={() => setFilters(emptyFilters())}>
              Clear filters
            </button>
          </div>
        </div>

        <div className="card">
          <h2>Key Metrics</h2>
          <div className="metrics">
            <div className="metric">
              <div className="metric-label">Total Employees</div>
              <div className="metric-value">{summary ? summary.total_employees.toLocaleString() : '-'}</div>
            </div>
            <div className="metric">
              <div className="metric-label">Average Salary</div>
              <div className="metric-value">{summary ? formatMoney(summary.average_salary) : '-'}</div>
            </div>
            <div className="metric">
              <div className="metric-label">Average Tenure (yrs)</div>
              <div className="metric-value">{summary ? summary.average_tenure_years.toFixed(2) : '-'}</div>
            </div>
            <div className="metric">
              <div className="metric-label">Attrition Rate</div>
              <div className="metric-value">{summary ? formatPercentFraction(summary.attrition_rate) : '-'}</div>
            </div>
          </div>
        </div>
      </section>

      <section className="grid charts">
        <div className="card">
          <h2>Employees by Department (Bar)</h2>
          <Bar
            data={barChart as any}
            options={{
              responsive: true,
              maintainAspectRatio: false,
              plugins: { legend: { display: false } },
            }}
            onClick={
              ((...args: any[]) => {
                const elements = args[1] as any[] | undefined
                if (!elements || elements.length < 1) return
                onBarClick(elements[0].index)
              }) as any
            }
          />
          <div className="hint">Click a bar to drill down into that department.</div>
        </div>

        <div className="card">
          <h2>Gender Distribution (Donut)</h2>
          <div style={{ height: 320 }}>
            <Pie
              data={pieChart as any}
              options={{ responsive: true, maintainAspectRatio: false, plugins: { legend: { position: 'bottom' } } }}
              onClick={
                ((...args: any[]) => {
                  const elements = args[1] as any[] | undefined
                  if (!elements || elements.length < 1) return
                  onPieClick(elements[0].index)
                }) as any
              }
            />
          </div>
          <div className="hint">Click a segment to filter the employee table by gender.</div>
        </div>

        <div className="card charts-wide">
          <h2>Hiring Trend (Line)</h2>
          <div style={{ height: 320 }}>
            <Line
              data={lineChart as any}
              options={{ responsive: true, maintainAspectRatio: false, plugins: { legend: { position: 'bottom' } } }}
            />
          </div>
        </div>

        <div className="card">
          <h2>Salary vs Performance (Scatter)</h2>
          <div style={{ height: 320 }}>
            <Scatter
              data={scatterChart as any}
              options={{
                responsive: true,
                maintainAspectRatio: false,
                scales: {
                  x: { title: { display: true, text: 'Salary (USD)' } },
                  y: { title: { display: true, text: 'Performance Score' } },
                },
              }}
            />
          </div>
          <div className="hint">Outliers are highlighted based on z-score thresholding.</div>
        </div>
      </section>

      <section className="card table-card">
        <h2>Drill-Down: Employee Records</h2>
        <div className="table-controls">
          <div className="control">
            <label>Sort By</label>
            <select value={sortBy} onChange={(e) => setSortBy(e.target.value as any)}>
              <option value="hire_date">Hire date</option>
              <option value="salary">Salary</option>
              <option value="performance_score">Performance score</option>
            </select>
          </div>
          <div className="control">
            <label>Order</label>
            <select value={sortOrder} onChange={(e) => setSortOrder(e.target.value as any)}>
              <option value="desc">Descending</option>
              <option value="asc">Ascending</option>
            </select>
          </div>
          <div className="control">
            <label>Page size</label>
            <select value={pageSize} onChange={(e) => setPageSize(Number(e.target.value))}>
              <option value={10}>10</option>
              <option value={25}>25</option>
              <option value={50}>50</option>
            </select>
          </div>
        </div>

        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Employee ID</th>
                <th>Name</th>
                <th>Department</th>
                <th>Job Role</th>
                <th>Hire Date</th>
                <th>Location</th>
                <th>Gender</th>
                <th>Salary</th>
                <th>Tenure (yrs)</th>
                <th>Perf. Score</th>
                <th>Attrition</th>
                <th>Outlier</th>
              </tr>
            </thead>
            <tbody>
              {table?.items?.length ? (
                table.items.map((e) => (
                  <tr key={e.id}>
                    <td>{e.employee_id}</td>
                    <td>{e.name}</td>
                    <td>{e.department}</td>
                    <td>{e.job_role}</td>
                    <td>{e.hire_date}</td>
                    <td>{e.location}</td>
                    <td>{e.gender}</td>
                    <td>{formatMoney(e.salary)}</td>
                    <td>{e.tenure_years.toFixed(2)}</td>
                    <td>{e.performance_score.toFixed(2)}</td>
                    <td>{e.attrition ? 'Yes' : 'No'}</td>
                    <td>{anomaliesByEmployeeId.has(e.employee_id) ? 'Yes' : 'No'}</td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan={12} className="empty">
                    No records for the selected filters.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        <div className="pagination">
          <button className="ghost" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
            Prev
          </button>
          <div className="page-info">
            Page {table?.page ?? page} of {table ? Math.max(1, Math.ceil(table.total_count / table.page_size)) : '-'}
          </div>
          <button
            className="ghost"
            disabled={!table || page >= Math.ceil(table.total_count / table.page_size)}
            onClick={() => setPage((p) => p + 1)}
          >
            Next
          </button>
        </div>
      </section>
    </div>
  )
}
