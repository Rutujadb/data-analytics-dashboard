from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from pydantic import BaseModel, Field


class IngestResponse(BaseModel):
    dataset_id: int
    record_count: int
    error_count: int
    duplicate_count: int


class EmployeeOut(BaseModel):
    id: int
    dataset_id: int
    employee_id: str
    name: str
    department: str
    job_role: str
    hire_date: dt.date
    salary: float
    location: str
    gender: str
    performance_score: float
    attrition: bool

    tenure_years: float
    salary_band: str


class EmployeeListResponse(BaseModel):
    dataset_id: int
    total_count: int
    page: int
    page_size: int
    items: list[EmployeeOut]


class AnalyticsSummaryResponse(BaseModel):
    dataset_id: int
    total_employees: int
    average_salary: float
    average_tenure_years: float
    attrition_rate: float = Field(description="Attrition rate as fraction between 0 and 1")


class TrendPoint(BaseModel):
    month: str = Field(description="YYYY-MM")
    total_employees: int
    attrition_rate: float


class DepartmentSeries(BaseModel):
    department: str
    points: list[TrendPoint]


class TrendsResponse(BaseModel):
    dataset_id: int
    points: list[TrendPoint] = []
    department_series: list[DepartmentSeries] | None = None


DistributionDimension = Literal["department", "location", "job_role", "gender", "salary_band"]
DistributionStat = Literal["count", "avg_salary", "avg_tenure", "attrition_rate"]


class DistributionPoint(BaseModel):
    label: str
    value: float


class DistributionResponse(BaseModel):
    dataset_id: int
    dimension: DistributionDimension
    stat: DistributionStat
    points: list[DistributionPoint]


class AnomalyOut(BaseModel):
    id: int
    dataset_id: int
    employee_id: str
    name: str
    department: str
    job_role: str
    metric: Literal["salary", "tenure", "performance"]
    z_score: float
    is_anomaly: bool
    salary: float
    tenure_years: float
    performance_score: float
    attrition: bool


class AnomaliesResponse(BaseModel):
    dataset_id: int
    anomalies: list[AnomalyOut]


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class LoginRequest(BaseModel):
    username: str
    password: str


class UploadRequest(BaseModel):
    filename: str
    # Base64-encoded raw file bytes (CSV or JSON).
    content_b64: str


class HealthResponse(BaseModel):
    status: Literal["ok"]


class ExportNote(BaseModel):
    filename: str
    row_count: int
    columns: list[str]

    class Config:
        json_schema_extra = {"example": {"filename": "employees_export.csv", "row_count": 10, "columns": ["employee_id", "name"]}}

