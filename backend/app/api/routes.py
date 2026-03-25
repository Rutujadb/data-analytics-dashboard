from __future__ import annotations

import csv
import base64
import io
import datetime as dt
from collections.abc import Iterable
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.security import create_access_token, verify_access_token, verify_password
from ..db import get_db
from ..models import Anomaly, Dataset, Employee, User
from ..services.pipeline import Aggregation, Ingestion, Transformation
from ..schemas import (
    AnomaliesResponse,
    AnomalyOut,
    AnalyticsSummaryResponse,
    EmployeeListResponse,
    EmployeeOut,
    HealthResponse,
    IngestResponse,
    LoginRequest,
    UploadRequest,
    TokenResponse,
    TrendsResponse,
    DistributionResponse,
    DistributionDimension,
    DistributionStat,
)


router = APIRouter()


def _parse_csv_list(value: str | None) -> list[str] | None:
    if value is None:
        return None
    parts = [p.strip() for p in value.split(",")]
    parts = [p for p in parts if p]
    return parts or None


def _get_dataset_id(db: Session, dataset_id: int | None) -> int:
    if dataset_id is not None:
        return dataset_id
    latest = db.query(Dataset).filter(Dataset.status == "processed").order_by(Dataset.id.desc()).first()
    if not latest:
        raise HTTPException(status_code=404, detail="No processed dataset found. Upload a CSV/JSON first.")
    return latest.id


def get_password_hash(password: str) -> str:
    # Kept for backward compatibility if referenced elsewhere.
    # Importing hash_password here would create a circular import in some setups.
    # Seed users only (see main.py) uses the same PBKDF2 format.
    raise RuntimeError("get_password_hash is not used in this build; see core.security.hash_password.")


async def get_current_user(
    db: Session = Depends(get_db),
    authorization: str | None = Header(default=None),
) -> User | None:
    if not settings.enable_auth:
        return None

    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing Bearer token")

    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = verify_access_token(token, secret=settings.jwt_secret)
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")

    username: str | None = payload.get("sub")
    if not username:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")

    user = db.query(User).filter(User.username == username).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    return user


def _employee_to_out(e: Employee) -> EmployeeOut:
    return EmployeeOut(
        id=e.id,
        dataset_id=e.dataset_id,
        employee_id=e.employee_id,
        name=e.name,
        department=e.department,
        job_role=e.job_role,
        hire_date=e.hire_date,
        salary=float(e.salary),
        location=e.location,
        gender=e.gender,
        performance_score=float(e.performance_score),
        attrition=bool(e.attrition),
        tenure_years=float(e.tenure_years),
        salary_band=e.salary_band,
    )


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok")


@router.post("/auth/login", response_model=TokenResponse)
def login(
    login: LoginRequest,
    db: Session = Depends(get_db),
) -> TokenResponse:
    if not settings.enable_auth:
        raise HTTPException(status_code=400, detail="Auth is disabled in this environment.")

    user = db.query(User).filter(User.username == login.username).first()
    if not user or not verify_password(login.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect username or password")
    token = create_access_token(
        user.username,
        secret=settings.jwt_secret,
        expire_minutes=settings.jwt_expire_minutes,
    )
    return TokenResponse(access_token=token)


@router.post("/upload", response_model=IngestResponse, status_code=201)
async def upload_dataset(
    payload: UploadRequest,
    db: Session = Depends(get_db),
    _: User | None = Depends(get_current_user),
) -> IngestResponse:
    if not payload.filename:
        raise HTTPException(status_code=400, detail="File name is missing.")

    try:
        content = base64.b64decode(payload.content_b64)
    except Exception as e:
        raise HTTPException(status_code=400, detail="Invalid base64 content.") from e
    try:
        result = Ingestion().ingest(
            db,
            filename=payload.filename,
            content=content,
            content_type=None,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return IngestResponse(**result)


@router.get("/employees", response_model=EmployeeListResponse)
def list_employees(
    db: Session = Depends(get_db),
    _: User | None = Depends(get_current_user),
    dataset_id: int | None = Query(default=None),
    department: str | None = Query(default=None, description="Comma-separated list"),
    location: str | None = None,
    job_role: str | None = None,
    gender: str | None = None,
    start_date: dt.date | None = None,
    end_date: dt.date | None = None,
    salary_min: float | None = None,
    salary_max: float | None = None,
    attrition: bool | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=settings.default_page_size, ge=1, le=settings.max_page_size),
    sort_by: Literal["hire_date", "salary", "performance_score"] = "hire_date",
    sort_order: Literal["asc", "desc"] = "desc",
) -> EmployeeListResponse:
    dataset_id_final = _get_dataset_id(db, dataset_id)

    dep_list = _parse_csv_list(department)

    q = db.query(Employee).filter(Employee.dataset_id == dataset_id_final)
    if dep_list:
        q = q.filter(Employee.department.in_(dep_list))
    if location:
        q = q.filter(Employee.location == location)
    if job_role:
        q = q.filter(Employee.job_role == job_role)
    if gender:
        q = q.filter(Employee.gender == gender.title())
    if start_date:
        q = q.filter(Employee.hire_date >= start_date)
    if end_date:
        q = q.filter(Employee.hire_date <= end_date)
    if salary_min is not None:
        q = q.filter(Employee.salary >= salary_min)
    if salary_max is not None:
        q = q.filter(Employee.salary <= salary_max)
    if attrition is not None:
        q = q.filter(Employee.attrition == attrition)

    sort_col = {
        "hire_date": Employee.hire_date,
        "salary": Employee.salary,
        "performance_score": Employee.performance_score,
    }[sort_by]
    if sort_order == "asc":
        q = q.order_by(sort_col.asc())
    else:
        q = q.order_by(sort_col.desc())

    total = q.count()
    offset = (page - 1) * page_size
    items = q.offset(offset).limit(page_size).all()

    return EmployeeListResponse(
        dataset_id=dataset_id_final,
        total_count=total,
        page=page,
        page_size=page_size,
        items=[_employee_to_out(e) for e in items],
    )


@router.get("/employees/{employee_id}", response_model=EmployeeOut)
def get_employee(
    employee_id: str,
    db: Session = Depends(get_db),
    _: User | None = Depends(get_current_user),
    dataset_id: int | None = Query(default=None),
) -> EmployeeOut:
    dataset_id_final = _get_dataset_id(db, dataset_id)
    e = (
        db.query(Employee)
        .filter(Employee.dataset_id == dataset_id_final)
        .filter(Employee.employee_id == employee_id)
        .first()
    )
    if not e:
        raise HTTPException(status_code=404, detail="Employee not found.")
    return _employee_to_out(e)


@router.get("/analytics/summary", response_model=AnalyticsSummaryResponse)
def analytics_summary(
    db: Session = Depends(get_db),
    _: User | None = Depends(get_current_user),
    dataset_id: int | None = Query(default=None),
    department: str | None = Query(default=None, description="Comma-separated list"),
    location: str | None = None,
    job_role: str | None = None,
    gender: str | None = None,
    start_date: dt.date | None = None,
    end_date: dt.date | None = None,
    salary_min: float | None = None,
    salary_max: float | None = None,
    attrition: bool | None = None,
) -> AnalyticsSummaryResponse:
    dataset_id_final = _get_dataset_id(db, dataset_id)
    q = db.query(Employee).filter(Employee.dataset_id == dataset_id_final)
    q = _apply_employee_filters(
        q,
        department=department,
        location=location,
        job_role=job_role,
        gender=gender,
        start_date=start_date,
        end_date=end_date,
        salary_min=salary_min,
        salary_max=salary_max,
        attrition=attrition,
    )
    rows = q.all()
    result = Aggregation().summary_from_rows(rows=rows, dataset_id=dataset_id_final)
    return AnalyticsSummaryResponse(**result)


@router.get("/analytics/trends", response_model=TrendsResponse)
def analytics_trends(
    db: Session = Depends(get_db),
    _: User | None = Depends(get_current_user),
    dataset_id: int | None = Query(default=None),
    by: Literal["total", "department"] = Query(default="total"),
    department: str | None = Query(default=None, description="Comma-separated list"),
    location: str | None = None,
    job_role: str | None = None,
    gender: str | None = None,
    start_date: dt.date | None = None,
    end_date: dt.date | None = None,
    salary_min: float | None = None,
    salary_max: float | None = None,
    attrition: bool | None = None,
) -> Any:
    dataset_id_final = _get_dataset_id(db, dataset_id)
    q = db.query(Employee).filter(Employee.dataset_id == dataset_id_final)
    q = _apply_employee_filters(
        q,
        department=department,
        location=location,
        job_role=job_role,
        gender=gender,
        start_date=start_date,
        end_date=end_date,
        salary_min=salary_min,
        salary_max=salary_max,
        attrition=attrition,
    )
    rows = q.all()
    result = Aggregation().trends_from_rows(rows=rows, dataset_id=dataset_id_final, by=by)
    return result


@router.get("/analytics/anomalies", response_model=AnomaliesResponse)
def analytics_anomalies(
    db: Session = Depends(get_db),
    _: User | None = Depends(get_current_user),
    dataset_id: int | None = Query(default=None),
    metric: Literal["salary", "tenure", "performance"] | None = Query(default=None),
    department: str | None = Query(default=None, description="Comma-separated list"),
    location: str | None = None,
    job_role: str | None = None,
    gender: str | None = None,
    start_date: dt.date | None = None,
    end_date: dt.date | None = None,
    salary_min: float | None = None,
    salary_max: float | None = None,
    attrition: bool | None = None,
) -> AnomaliesResponse:
    dataset_id_final = _get_dataset_id(db, dataset_id)

    employee_q = db.query(Employee).filter(Employee.dataset_id == dataset_id_final)
    employee_q = _apply_employee_filters(
        employee_q,
        department=department,
        location=location,
        job_role=job_role,
        gender=gender,
        start_date=start_date,
        end_date=end_date,
        salary_min=salary_min,
        salary_max=salary_max,
        attrition=attrition,
    )
    employees = employee_q.all()
    employee_ids = [e.employee_id for e in employees]
    if not employee_ids:
        return AnomaliesResponse(dataset_id=dataset_id_final, anomalies=[])

    q = db.query(Anomaly).filter(Anomaly.dataset_id == dataset_id_final, Anomaly.is_anomaly == True)  # noqa: E712
    q = q.filter(Anomaly.employee_id.in_(employee_ids))
    if metric:
        q = q.filter(Anomaly.metric == metric)

    anomalies = q.order_by(func.abs(Anomaly.z_score).desc()).all()
    if not anomalies:
        return AnomaliesResponse(dataset_id=dataset_id_final, anomalies=[])

    # Fetch employee fields for each anomaly.
    employee_by_emp_id = {
        e.employee_id: e
        for e in employees
    }

    outs: list[AnomalyOut] = []
    for a in anomalies:
        e = employee_by_emp_id.get(a.employee_id)
        if not e:
            continue
        outs.append(
            AnomalyOut(
                id=a.id,
                dataset_id=a.dataset_id,
                employee_id=a.employee_id,
                name=e.name,
                department=e.department,
                job_role=e.job_role,
                metric=a.metric,
                z_score=float(a.z_score),
                is_anomaly=bool(a.is_anomaly),
                salary=float(e.salary),
                tenure_years=float(e.tenure_years),
                performance_score=float(e.performance_score),
                attrition=bool(e.attrition),
            )
        )

    return AnomaliesResponse(dataset_id=dataset_id_final, anomalies=outs)


@router.get("/analytics/distribution", response_model=DistributionResponse)
def analytics_distribution(
    db: Session = Depends(get_db),
    _: User | None = Depends(get_current_user),
    dataset_id: int | None = Query(default=None),
    dimension: DistributionDimension = Query(default="department"),
    stat: DistributionStat = Query(default="count"),
    department: str | None = Query(default=None, description="Comma-separated list"),
    location: str | None = None,
    job_role: str | None = None,
    gender: str | None = None,
    start_date: dt.date | None = None,
    end_date: dt.date | None = None,
    salary_min: float | None = None,
    salary_max: float | None = None,
    attrition: bool | None = None,
) -> DistributionResponse:
    dataset_id_final = _get_dataset_id(db, dataset_id)
    q = db.query(Employee).filter(Employee.dataset_id == dataset_id_final)
    q = _apply_employee_filters(
        q,
        department=department,
        location=location,
        job_role=job_role,
        gender=gender,
        start_date=start_date,
        end_date=end_date,
        salary_min=salary_min,
        salary_max=salary_max,
        attrition=attrition,
    )
    rows = q.all()
    result = Aggregation().distribution_from_rows(
        rows=rows, dataset_id=dataset_id_final, dimension=dimension, stat=stat
    )
    return DistributionResponse(**result)


def _apply_employee_filters(
    q,
    *,
    department: str | None,
    location: str | None,
    job_role: str | None,
    gender: str | None,
    start_date: dt.date | None,
    end_date: dt.date | None,
    salary_min: float | None,
    salary_max: float | None,
    attrition: bool | None,
) -> Any:
    dep_list = _parse_csv_list(department)
    if dep_list:
        q = q.filter(Employee.department.in_(dep_list))
    if location:
        q = q.filter(Employee.location == location)
    if job_role:
        q = q.filter(Employee.job_role == job_role)
    if gender:
        q = q.filter(Employee.gender == gender.title())
    if start_date:
        q = q.filter(Employee.hire_date >= start_date)
    if end_date:
        q = q.filter(Employee.hire_date <= end_date)
    if salary_min is not None:
        q = q.filter(Employee.salary >= salary_min)
    if salary_max is not None:
        q = q.filter(Employee.salary <= salary_max)
    if attrition is not None:
        q = q.filter(Employee.attrition == attrition)
    return q


@router.get("/export")
def export_employees(
    db: Session = Depends(get_db),
    _: User | None = Depends(get_current_user),
    dataset_id: int | None = Query(default=None),
    department: str | None = None,
    location: str | None = None,
    job_role: str | None = None,
    gender: str | None = None,
    start_date: dt.date | None = None,
    end_date: dt.date | None = None,
    salary_min: float | None = None,
    salary_max: float | None = None,
    attrition: bool | None = None,
) -> Any:
    from fastapi.responses import StreamingResponse

    dataset_id_final = _get_dataset_id(db, dataset_id)

    q = db.query(Employee).filter(Employee.dataset_id == dataset_id_final)
    q = _apply_employee_filters(
        q,
        department=department,
        location=location,
        job_role=job_role,
        gender=gender,
        start_date=start_date,
        end_date=end_date,
        salary_min=salary_min,
        salary_max=salary_max,
        attrition=attrition,
    )

    rows = q.order_by(Employee.hire_date.desc()).all()
    columns = [
        "employee_id",
        "name",
        "department",
        "job_role",
        "hire_date",
        "salary",
        "location",
        "gender",
        "performance_score",
        "attrition",
        "tenure_years",
        "salary_band",
    ]

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(columns)
    for e in rows:
        writer.writerow(
            [
                e.employee_id,
                e.name,
                e.department,
                e.job_role,
                e.hire_date.isoformat(),
                e.salary,
                e.location,
                e.gender,
                e.performance_score,
                str(e.attrition),
                e.tenure_years,
                e.salary_band,
            ]
        )

    filename = f"employees_export_{dataset_id_final}.csv"
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    return StreamingResponse(io.BytesIO(output.getvalue().encode("utf-8")), media_type="text/csv", headers=headers)

