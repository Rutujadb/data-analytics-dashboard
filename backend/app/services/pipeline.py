from __future__ import annotations

import csv
import io
import json
import math
import datetime as dt
from typing import Any, Iterable

from sqlalchemy.orm import Session

from ..core.config import settings
from ..models import Anomaly, Dataset, Employee


REQUIRED_COLUMNS = [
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
]


def _normalize_column_name(col: str) -> str:
    return col.strip().lower()


def _parse_bool(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    s = str(value).strip().lower()
    if s in {"true", "1", "yes", "y"}:
        return True
    if s in {"false", "0", "no", "n"}:
        return False
    return None


def _parse_date(value: Any) -> dt.date | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if isinstance(value, dt.date):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        # Best-effort: handle Excel serial dates.
        try:
            days = int(value)
            base = dt.date(1899, 12, 30)
            return base + dt.timedelta(days=days)
        except Exception:
            return None

    s = str(value).strip()
    if not s:
        return None
    # Try ISO first
    try:
        return dt.date.fromisoformat(s)
    except Exception:
        pass

    # Common HR export formats
    for fmt in (
        "%Y/%m/%d",
        "%m/%d/%Y",
        "%d/%m/%Y",
        "%m-%d-%Y",
        "%d-%m-%Y",
        "%Y.%m.%d",
    ):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except Exception:
            continue

    return None


def _parse_float(value: Any) -> float | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    try:
        return float(value)
    except Exception:
        return None


def _safe_str(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    return s if s else None


def _salary_band(salary: float) -> str:
    # Simple banding used for dashboard filtering.
    if salary < 50000:
        return "Low"
    if salary < 100000:
        return "Mid"
    return "High"


class Ingestion:
    def __init__(self, max_bytes: int = settings.upload_max_bytes):
        self.max_bytes = max_bytes

    def ingest(
        self,
        db: Session,
        *,
        filename: str,
        content: bytes,
        content_type: str | None,
    ) -> dict[str, int | str]:
        """
        Returns record counts. Inserted rows are performed by caller (pipeline stages).
        """
        ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
        if ext not in {"csv", "json"}:
            raise ValueError("Invalid file format. Upload CSV or JSON.")
        if len(content) > self.max_bytes:
            raise ValueError(f"File too large. Max size is {self.max_bytes} bytes.")

        parsed_records, error_count, duplicate_count = self.parse(content, ext=ext)

        dataset = Dataset(
            filename=filename,
            record_count=len(parsed_records),
            error_count=error_count,
            duplicate_count=duplicate_count,
            status="processed",
        )
        db.add(dataset)
        db.flush()  # get dataset.id

        transformed = Transformation().transform(parsed_records)
        # Rows can still be skipped during transformation if required values can't be parsed.
        transformation_skips = len(parsed_records) - len(transformed)
        total_error_count = error_count + transformation_skips

        db.add_all([Employee(**rec, dataset_id=dataset.id) for rec in transformed])

        db.flush()

        AnomalyDetection().compute_and_store(db, dataset_id=dataset.id)

        db.commit()

        return {
            "dataset_id": dataset.id,
            "record_count": len(transformed),
            "error_count": total_error_count,
            "duplicate_count": duplicate_count,
        }

    def parse(self, content: bytes, *, ext: str) -> tuple[list[dict[str, Any]], int, int]:
        if ext == "csv":
            return self._parse_csv(content)
        if ext == "json":
            return self._parse_json(content)
        raise ValueError("Unsupported file type.")

    def _parse_csv(self, content: bytes) -> tuple[list[dict[str, Any]], int, int]:
        try:
            text = content.decode("utf-8-sig")
        except Exception:
            # Fall back to a lossy decode.
            text = content.decode("utf-8", errors="replace")

        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise ValueError("CSV missing header row.")

        column_map = {_normalize_column_name(c): c for c in reader.fieldnames}
        missing = [c for c in REQUIRED_COLUMNS if c not in column_map]
        if missing:
            raise ValueError(f"Missing required columns: {', '.join(missing)}")

        # Deduplicate by employee_id within the uploaded file.
        seen: set[str] = set()
        error_count = 0
        duplicate_count = 0
        records: list[dict[str, Any]] = []

        for row in reader:
            row_dict = {_col: row.get(_orig) for _col, _orig in ((r, column_map[r]) for r in REQUIRED_COLUMNS)}
            employee_id = _safe_str(row_dict.get("employee_id"))
            if not employee_id:
                error_count += 1
                continue
            if employee_id in seen:
                duplicate_count += 1
                continue
            seen.add(employee_id)

            # Keep raw; transformation stage will validate/convert.
            records.append(row_dict)

        return records, error_count, duplicate_count

    def _parse_json(self, content: bytes) -> tuple[list[dict[str, Any]], int, int]:
        try:
            payload = json.loads(content.decode("utf-8"))
        except Exception as e:
            raise ValueError(f"Failed to parse JSON: {e}") from e
        if not isinstance(payload, list):
            raise ValueError("JSON must be an array of employee objects.")

        seen: set[str] = set()
        error_count = 0
        duplicate_count = 0
        records: list[dict[str, Any]] = []

        for obj in payload:
            if not isinstance(obj, dict):
                error_count += 1
                continue
            # Normalize keys.
            normalized = {_normalize_column_name(k): v for k, v in obj.items()}
            missing = [c for c in REQUIRED_COLUMNS if c not in normalized]
            if missing:
                error_count += 1
                continue

            employee_id = _safe_str(normalized.get("employee_id"))
            if not employee_id:
                error_count += 1
                continue
            if employee_id in seen:
                duplicate_count += 1
                continue
            seen.add(employee_id)

            records.append({c: normalized.get(c) for c in REQUIRED_COLUMNS})

        return records, error_count, duplicate_count


class Transformation:
    def transform(self, records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        transformed: list[dict[str, Any]] = []
        today = dt.date.today()

        for r in records:
            employee_id = _safe_str(r.get("employee_id"))
            name = _safe_str(r.get("name"))
            department = _safe_str(r.get("department"))
            job_role = _safe_str(r.get("job_role"))
            hire_date = _parse_date(r.get("hire_date"))
            salary = _parse_float(r.get("salary"))
            location = _safe_str(r.get("location"))
            gender = _safe_str(r.get("gender"))
            performance_score = _parse_float(r.get("performance_score"))
            attrition = _parse_bool(r.get("attrition"))

            if not all([employee_id, name, department, job_role, hire_date, salary, location, gender is not None, performance_score is not None, attrition is not None]):
                # Transformation stage is tolerant: skip invalid rows.
                continue

            tenure_years = max(0.0, (today - hire_date).days / 365.25)
            salary_band = _salary_band(salary)

            gender_norm = gender.strip().title()
            if gender_norm.lower() in {"m", "male"}:
                gender_norm = "Male"
            elif gender_norm.lower() in {"f", "female"}:
                gender_norm = "Female"

            transformed.append(
                {
                    "employee_id": employee_id,
                    "name": name,
                    "department": department,
                    "job_role": job_role,
                    "hire_date": hire_date,
                    "salary": float(salary),
                    "location": location,
                    "gender": gender_norm,
                    "performance_score": float(performance_score),
                    "attrition": bool(attrition),
                    "tenure_years": float(tenure_years),
                    "salary_band": salary_band,
                }
            )
        return transformed


class Aggregation:
    def summary_from_rows(self, *, rows: list[Employee], dataset_id: int) -> dict[str, Any]:
        total = len(rows)
        if total == 0:
            return {
                "dataset_id": dataset_id,
                "total_employees": 0,
                "average_salary": 0.0,
                "average_tenure_years": 0.0,
                "attrition_rate": 0.0,
            }

        salary_sum = 0.0
        tenure_sum = 0.0
        attr_sum = 0.0
        for r in rows:
            salary_sum += float(r.salary)
            tenure_sum += float(r.tenure_years)
            if r.attrition:
                attr_sum += 1.0

        return {
            "dataset_id": dataset_id,
            "total_employees": total,
            "average_salary": float(salary_sum / total),
            "average_tenure_years": float(tenure_sum / total),
            "attrition_rate": float(attr_sum / total),
        }

    def summary(self, db: Session, *, dataset_id: int) -> dict[str, Any]:
        # Compute in Python to keep SQL dialect differences small.
        rows = db.query(Employee).filter(Employee.dataset_id == dataset_id).all()
        return self.summary_from_rows(rows=rows, dataset_id=dataset_id)

    def trends_from_rows(self, *, rows: list[Employee], dataset_id: int, by: str = "total") -> dict[str, Any]:
        if not rows:
            return {"dataset_id": dataset_id, "points": [], "department_series": None}

        def month_str(d: dt.date) -> str:
            return f"{d.year:04d}-{d.month:02d}"

        if by == "total":
            grouped: dict[str, dict[str, float]] = {}
            for r in rows:
                m = month_str(r.hire_date)
                if m not in grouped:
                    grouped[m] = {"count": 0.0, "attr_sum": 0.0}
                grouped[m]["count"] += 1.0
                if r.attrition:
                    grouped[m]["attr_sum"] += 1.0

            points: list[dict[str, Any]] = []
            for m in sorted(grouped.keys()):
                bucket = grouped[m]
                total_employees = int(bucket["count"])
                points.append(
                    {
                        "month": m,
                        "total_employees": total_employees,
                        "attrition_rate": float(bucket["attr_sum"] / bucket["count"]) if bucket["count"] else 0.0,
                    }
                )
            return {"dataset_id": dataset_id, "points": points}

        if by == "department":
            dept_totals: dict[str, int] = {}
            for r in rows:
                dept_totals[r.department] = dept_totals.get(r.department, 0) + 1
            top_depts = sorted(dept_totals.keys(), key=lambda d: dept_totals[d], reverse=True)[:5]

            series = []
            for dept in top_depts:
                grouped: dict[str, dict[str, float]] = {}
                for r in rows:
                    if r.department != dept:
                        continue
                    m = month_str(r.hire_date)
                    if m not in grouped:
                        grouped[m] = {"count": 0.0, "attr_sum": 0.0}
                    grouped[m]["count"] += 1.0
                    if r.attrition:
                        grouped[m]["attr_sum"] += 1.0

                dept_points: list[dict[str, Any]] = []
                for m in sorted(grouped.keys()):
                    bucket = grouped[m]
                    dept_points.append(
                        {
                            "month": m,
                            "total_employees": int(bucket["count"]),
                            "attrition_rate": float(bucket["attr_sum"] / bucket["count"]) if bucket["count"] else 0.0,
                        }
                    )
                series.append({"department": dept, "points": dept_points})
            return {"dataset_id": dataset_id, "department_series": series}

        raise ValueError("Unsupported trends 'by' value.")

    def trends(self, db: Session, *, dataset_id: int, by: str = "total") -> dict[str, Any]:
        rows = db.query(Employee).filter(Employee.dataset_id == dataset_id).all()
        return self.trends_from_rows(rows=rows, dataset_id=dataset_id, by=by)

    def distribution_from_rows(
        self, *, rows: list[Employee], dataset_id: int, dimension: str, stat: str
    ) -> dict[str, Any]:
        if not rows:
            return {"dataset_id": dataset_id, "dimension": dimension, "stat": stat, "points": []}

        def get_label(r: Employee) -> str:
            if dimension == "department":
                return r.department
            if dimension == "location":
                return r.location
            if dimension == "job_role":
                return r.job_role
            if dimension == "gender":
                return r.gender
            if dimension == "salary_band":
                return r.salary_band
            raise ValueError("Unsupported distribution dimension.")

        agg: dict[str, dict[str, float]] = {}
        for r in rows:
            label = get_label(r)
            if label not in agg:
                agg[label] = {"count": 0.0, "salary_sum": 0.0, "tenure_sum": 0.0, "attr_sum": 0.0}
            bucket = agg[label]
            bucket["count"] += 1.0
            bucket["salary_sum"] += float(r.salary)
            bucket["tenure_sum"] += float(r.tenure_years)
            if r.attrition:
                bucket["attr_sum"] += 1.0

        points: list[dict[str, Any]] = []
        for label, bucket in agg.items():
            if stat == "count":
                value = bucket["count"]
            elif stat == "avg_salary":
                value = bucket["salary_sum"] / bucket["count"] if bucket["count"] else 0.0
            elif stat == "avg_tenure":
                value = bucket["tenure_sum"] / bucket["count"] if bucket["count"] else 0.0
            elif stat == "attrition_rate":
                value = bucket["attr_sum"] / bucket["count"] if bucket["count"] else 0.0
            else:
                raise ValueError("Unsupported distribution stat.")

            points.append({"label": str(label), "value": float(value)})

        points.sort(key=lambda x: x["value"], reverse=True)
        return {"dataset_id": dataset_id, "dimension": dimension, "stat": stat, "points": points}

    def distribution(self, db: Session, *, dataset_id: int, dimension: str, stat: str) -> dict[str, Any]:
        rows = db.query(Employee).filter(Employee.dataset_id == dataset_id).all()
        return self.distribution_from_rows(rows=rows, dataset_id=dataset_id, dimension=dimension, stat=stat)


class AnomalyDetection:
    def compute_and_store(self, db: Session, *, dataset_id: int) -> None:
        # Replace anomalies for this dataset.
        db.query(Anomaly).filter(Anomaly.dataset_id == dataset_id).delete(synchronize_session=False)
        db.flush()

        rows = db.query(Employee).filter(Employee.dataset_id == dataset_id).all()
        if not rows:
            return

        threshold = float(settings.anomaly_z_threshold)
        self._store_for_metric(db, dataset_id=dataset_id, rows=rows, metric="salary", get_value=lambda r: r.salary, threshold=threshold)
        self._store_for_metric(db, dataset_id=dataset_id, rows=rows, metric="tenure", get_value=lambda r: r.tenure_years, threshold=threshold)
        self._store_for_metric(
            db,
            dataset_id=dataset_id,
            rows=rows,
            metric="performance",
            get_value=lambda r: r.performance_score,
            threshold=threshold,
        )

        # Do not commit here; ingestion endpoint controls the transaction.

    def _store_for_metric(
        self,
        db: Session,
        *,
        dataset_id: int,
        rows: list[Employee],
        metric: str,
        get_value,
        threshold: float,
    ) -> None:
        values = [float(get_value(r)) for r in rows]
        if not values:
            return
        mean = sum(values) / len(values)
        var = sum((x - mean) ** 2 for x in values) / len(values)
        std = math.sqrt(var)
        if std == 0.0 or math.isnan(std):
            return

        for r in rows:
            x = float(get_value(r))
            z = (x - mean) / std
            if abs(z) >= threshold:
                db.add(
                    Anomaly(
                        dataset_id=dataset_id,
                        employee_id=r.employee_id,
                        metric=metric,
                        z_score=float(z),
                        is_anomaly=True,
                    )
                )

