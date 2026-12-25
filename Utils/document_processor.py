"""Document ingestion, PDF/Image parsing, and LLM-powered structured health extraction."""

import base64
import hashlib
import io
import json
import mimetypes
import re
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename

from Utils.config import settings
from Utils.database import db_session
from Utils.llm_service import LLMNotConfiguredError, llm_service

ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif"}
ALLOWED_PDF_EXTS = {".pdf"}
ALLOWED_TEXT_EXTS = {".txt", ".md"}
ALLOWED_EXTS = ALLOWED_IMAGE_EXTS | ALLOWED_PDF_EXTS | ALLOWED_TEXT_EXTS

VALID_DOC_TYPES = {"inbody", "medical_lab", "clinical_note", "other"}


# --- Canonical Biomarker Key Map for Cross-Week Longitudinal Trending ---

BIOMARKER_ALIASES: dict[str, tuple[str, str]] = {
    # (canonical_key, category)
    "glucose": ("fasting_glucose", "Metabolic"),
    "fasting glucose": ("fasting_glucose", "Metabolic"),
    "fbs": ("fasting_glucose", "Metabolic"),
    "blood sugar": ("fasting_glucose", "Metabolic"),
    "hba1c": ("hba1c", "Metabolic"),
    "a1c": ("hba1c", "Metabolic"),
    "hemoglobin a1c": ("hba1c", "Metabolic"),
    "insulin": ("insulin", "Metabolic"),
    "total cholesterol": ("total_cholesterol", "Lipid Panel"),
    "cholesterol": ("total_cholesterol", "Lipid Panel"),
    "ldl": ("ldl_cholesterol", "Lipid Panel"),
    "ldl-c": ("ldl_cholesterol", "Lipid Panel"),
    "ldl cholesterol": ("ldl_cholesterol", "Lipid Panel"),
    "hdl": ("hdl_cholesterol", "Lipid Panel"),
    "hdl-c": ("hdl_cholesterol", "Lipid Panel"),
    "hdl cholesterol": ("hdl_cholesterol", "Lipid Panel"),
    "triglycerides": ("triglycerides", "Lipid Panel"),
    "tg": ("triglycerides", "Lipid Panel"),
    "hemoglobin": ("hemoglobin", "CBC / Blood"),
    "hgb": ("hemoglobin", "CBC / Blood"),
    "hb": ("hemoglobin", "CBC / Blood"),
    "hematocrit": ("hematocrit", "CBC / Blood"),
    "hct": ("hematocrit", "CBC / Blood"),
    "rbc": ("rbc", "CBC / Blood"),
    "wbc": ("wbc", "CBC / Blood"),
    "platelets": ("platelets", "CBC / Blood"),
    "plt": ("platelets", "CBC / Blood"),
    "ferritin": ("ferritin", "Iron & Endurance"),
    "iron": ("serum_iron", "Iron & Endurance"),
    "serum iron": ("serum_iron", "Iron & Endurance"),
    "tibc": ("tibc", "Iron & Endurance"),
    "transferrin saturation": ("transferrin_saturation", "Iron & Endurance"),
    "vitamin d": ("vitamin_d", "Vitamins & Minerals"),
    "vit d": ("vitamin_d", "Vitamins & Minerals"),
    "25-oh vitamin d": ("vitamin_d", "Vitamins & Minerals"),
    "25(oh)d": ("vitamin_d", "Vitamins & Minerals"),
    "vitamin b12": ("vitamin_b12", "Vitamins & Minerals"),
    "b12": ("vitamin_b12", "Vitamins & Minerals"),
    "folate": ("folate", "Vitamins & Minerals"),
    "magnesium": ("magnesium", "Vitamins & Minerals"),
    "calcium": ("calcium", "Vitamins & Minerals"),
    "zinc": ("zinc", "Vitamins & Minerals"),
    "sodium": ("sodium", "Electrolytes"),
    "potassium": ("potassium", "Electrolytes"),
    "tsh": ("tsh", "Thyroid"),
    "free t4": ("free_t4", "Thyroid"),
    "ft4": ("free_t4", "Thyroid"),
    "free t3": ("free_t3", "Thyroid"),
    "ft3": ("free_t3", "Thyroid"),
    "creatinine": ("creatinine", "Kidney"),
    "bun": ("bun", "Kidney"),
    "egfr": ("egfr", "Kidney"),
    "uric acid": ("uric_acid", "Kidney"),
    "alt": ("alt", "Liver"),
    "sgpt": ("alt", "Liver"),
    "ast": ("ast", "Liver"),
    "sgot": ("ast", "Liver"),
    "alp": ("alp", "Liver"),
    "bilirubin": ("bilirubin", "Liver"),
    "crp": ("crp", "Inflammation"),
    "hs-crp": ("crp", "Inflammation"),
    "esr": ("esr", "Inflammation"),
    "cortisol": ("cortisol", "Hormones"),
    "testosterone": ("testosterone", "Hormones"),
    "ck": ("creatine_kinase", "Recovery"),
    "cpk": ("creatine_kinase", "Recovery"),
    "creatine kinase": ("creatine_kinase", "Recovery"),
}


def canonicalize_biomarker(name: str, fallback_category: str = "General") -> tuple[str, str]:
    clean = re.sub(r"\s+", " ", (name or "").strip().lower())
    clean_stripped = re.sub(r"[\(\):\[\]]", " ", clean)
    clean_stripped = re.sub(r"\s+", " ", clean_stripped).strip()
    if clean in BIOMARKER_ALIASES:
        return BIOMARKER_ALIASES[clean]
    if clean_stripped in BIOMARKER_ALIASES:
        return BIOMARKER_ALIASES[clean_stripped]
    for alias, mapped in BIOMARKER_ALIASES.items():
        if len(alias) >= 4 and alias in clean_stripped:
            return mapped
    slug = re.sub(r"[^a-z0-9\u0600-\u06ff]+", "_", clean_stripped).strip("_")
    return slug or "unknown_marker", fallback_category


def _to_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        # Convert Persian/Arabic digits to ASCII
        trans = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫", "01234567890123456789.")
        s = val.translate(trans).replace(",", "").strip()
        match = re.search(r"[-+]?\d+(?:\.\d+)?", s)
        if match:
            try:
                return float(match.group(0))
            except ValueError:
                return None
    return None


def _normalize_date(date_str: Optional[str]) -> Optional[str]:
    if not date_str:
        return None
    s = str(date_str).strip()
    if not s:
        return None
    # Match YYYY-MM-DD, YYYY/MM/DD, YYYY.MM.DD
    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1990 <= year <= 2100 and 1 <= month <= 12 and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"
    # Match DD/MM/YYYY or DD-MM-YYYY
    m = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s)
    if m:
        a, b, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1990 <= year <= 2100:
            if a > 12 and 1 <= b <= 12:
                return f"{year:04d}-{b:02d}-{a:02d}"
            elif 1 <= a <= 12 and 1 <= b <= 31:
                return f"{year:04d}-{a:02d}-{b:02d}"
    return None


# --- Pydantic Schemas for Structured LLM Extraction ---

class BodyMetricsSchema(BaseModel):
    weight_kg: Optional[float] = None
    height_cm: Optional[float] = None
    bmi: Optional[float] = None
    body_fat_pct: Optional[float] = None
    body_fat_mass_kg: Optional[float] = None
    skeletal_muscle_kg: Optional[float] = None
    lean_body_mass_kg: Optional[float] = None
    visceral_fat_level: Optional[float] = None
    bmr_kcal: Optional[float] = None
    total_body_water_l: Optional[float] = None
    body_water_pct: Optional[float] = None
    protein_kg: Optional[float] = None
    mineral_kg: Optional[float] = None
    inbody_score: Optional[float] = None
    waist_hip_ratio: Optional[float] = None
    target_weight_kg: Optional[float] = None
    fat_control_kg: Optional[float] = None
    muscle_control_kg: Optional[float] = None
    resting_hr_bpm: Optional[float] = None
    blood_pressure_sys: Optional[float] = None
    blood_pressure_dia: Optional[float] = None
    vo2_max: Optional[float] = None

    @field_validator("*", mode="before")
    @classmethod
    def coerce_numeric(cls, v: Any) -> Optional[float]:
        return _to_float(v)


class LabMarkerSchema(BaseModel):
    marker_name: str
    value_numeric: Optional[float] = None
    value_text: Optional[str] = None
    unit: Optional[str] = None
    reference_range: Optional[str] = None
    status: str = "unknown"
    category: str = "General"
    notes: Optional[str] = None

    @field_validator("value_numeric", mode="before")
    @classmethod
    def coerce_val(cls, v: Any) -> Optional[float]:
        return _to_float(v)

    @field_validator("status", mode="before")
    @classmethod
    def normalize_status(cls, v: Any) -> str:
        s = str(v or "unknown").strip().lower()
        if s in {"normal", "in range", "ok", "optimal"}:
            return "normal"
        if s in {"low", "below", "deficient", "l"}:
            return "low"
        if s in {"high", "above", "elevated", "h"}:
            return "high"
        if s in {"borderline", "warning", "mildly high", "mildly low"}:
            return "borderline"
        return "unknown"


class ExtractedDocumentSchema(BaseModel):
    report_type: str = "inbody"
    report_date: Optional[str] = None
    summary: str = ""
    body_metrics: BodyMetricsSchema = Field(default_factory=BodyMetricsSchema)
    lab_results: list[LabMarkerSchema] = Field(default_factory=list)
    segmental_analysis: dict[str, Any] = Field(default_factory=dict)
    clinical_notes: list[str] = Field(default_factory=list)
    extra_metrics: dict[str, Any] = Field(default_factory=dict)
    confidence: Optional[str] = None


# --- File Validation & Storage ---

def save_uploaded_file(file_obj: FileStorage, user_id: int) -> dict[str, Any]:
    """Validate and safely store an uploaded health report file for a user."""
    if not file_obj or not file_obj.filename:
        raise ValueError("No file selected for upload.")

    original_name = file_obj.filename.strip()
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_EXTS:
        allowed_list = ", ".join(sorted(ALLOWED_EXTS))
        raise ValueError(f"Unsupported file type '{ext}'. Allowed types: {allowed_list}")

    data = file_obj.read()
    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    if not data:
        raise ValueError("Uploaded file is empty.")
    if len(data) > max_bytes:
        raise ValueError(f"File exceeds maximum allowed size of {settings.MAX_UPLOAD_MB} MB.")

    file_hash = hashlib.sha256(data).hexdigest()
    safe_stem = secure_filename(Path(original_name).stem) or "health_report"
    unique_name = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}_{safe_stem}{ext}"

    user_dir = settings.UPLOAD_DIR / str(user_id)
    user_dir.mkdir(parents=True, exist_ok=True)
    stored_path = user_dir / unique_name
    stored_path.write_bytes(data)

    mime_type = file_obj.mimetype or mimetypes.guess_type(original_name)[0] or "application/octet-stream"

    return {
        "original_filename": original_name,
        "stored_path": str(stored_path),
        "mime_type": mime_type,
        "file_size": len(data),
        "file_hash": file_hash,
        "ext": ext,
    }


# --- PDF & Image Parsing Primitives ---

def _image_bytes_to_base64_jpeg(img_bytes: bytes, max_dim: int = 1800) -> dict[str, Any]:
    """Open image bytes (with optional HEIF support), orient, resize, and encode as JPEG base64."""
    from PIL import Image, ImageOps

    try:
        import pillow_heif  # type: ignore
        pillow_heif.register_heif_opener()
    except ImportError:
        pass

    with Image.open(io.BytesIO(img_bytes)) as img:
        img = ImageOps.exif_transpose(img)
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        elif img.mode == "L":
            img = img.convert("RGB")
        w, h = img.size
        if max(w, h) > max_dim:
            scale = max_dim / float(max(w, h))
            img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=86, optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return {"mime_type": "image/jpeg", "data_base64": b64, "width": img.size[0], "height": img.size[1]}


def _try_local_ocr(img_bytes: bytes) -> str:
    """Best-effort Tesseract OCR if both pytesseract and the tesseract binary exist."""
    if not shutil.which("tesseract"):
        return ""
    try:
        import pytesseract
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(img_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            return (pytesseract.image_to_string(img) or "").strip()
    except Exception:
        return ""


def _table_to_markdown(table: list[list[Any]]) -> str:
    if not table:
        return ""
    rows = []
    for row in table:
        cells = [re.sub(r"\s+", " ", str(c or "")).strip() for c in row]
        if any(cells):
            rows.append(cells)
    if not rows:
        return ""
    col_count = max(len(r) for r in rows)
    norm_rows = [r + [""] * (col_count - len(r)) for r in rows]
    header = "| " + " | ".join(norm_rows[0]) + " |"
    sep = "| " + " | ".join(["---"] * col_count) + " |"
    body = ["| " + " | ".join(r) + " |" for r in norm_rows[1:]]
    return "\n".join([header, sep] + body)


def extract_content_from_file(file_path: str) -> dict[str, Any]:
    """Extract raw text, markdown tables, and vision-ready images from PDF, image, or text files."""
    path = Path(file_path)
    ext = path.suffix.lower()
    warnings: list[str] = []
    text_parts: list[str] = []
    table_parts: list[str] = []
    vision_images: list[dict[str, Any]] = []
    page_count = 1
    is_scanned = False

    if ext in ALLOWED_TEXT_EXTS:
        raw_text = path.read_text(encoding="utf-8", errors="replace").strip()
        return {
            "raw_text": raw_text,
            "tables_markdown": "",
            "vision_images": [],
            "page_count": 1,
            "is_scanned": False,
            "warnings": warnings,
        }

    if ext in ALLOWED_PDF_EXTS:
        # 1. PyMuPDF text + page rendering
        try:
            import fitz  # PyMuPDF

            with fitz.open(str(path)) as doc:
                page_count = len(doc)
                total_chars = 0
                for idx, page in enumerate(doc):
                    page_text = (page.get_text("text") or "").strip()
                    if page_text:
                        text_parts.append(f"--- Page {idx + 1} ---\n{page_text}")
                        total_chars += len(page_text)
                # Render up to MAX_PDF_VISION_PAGES pages for Vision LLM (charts, InBody sheets, scans)
                render_limit = min(page_count, settings.MAX_PDF_VISION_PAGES)
                for idx in range(render_limit):
                    pix = doc[idx].get_pixmap(dpi=150, alpha=False)
                    png_bytes = pix.tobytes("png")
                    vision_images.append(_image_bytes_to_base64_jpeg(png_bytes, max_dim=1700))
                if total_chars < 60:
                    is_scanned = True
        except Exception as exc:
            warnings.append(f"PDF text/image parsing via PyMuPDF encountered an issue: {exc}")

        # 2. pdfplumber structured tables
        try:
            import pdfplumber

            with pdfplumber.open(str(path)) as pdf:
                for idx, page in enumerate(pdf.pages):
                    tables = page.extract_tables() or []
                    for t_idx, table in enumerate(tables):
                        md = _table_to_markdown(table)
                        if md:
                            table_parts.append(f"[Table p{idx + 1}.{t_idx + 1}]\n{md}")
        except Exception as exc:
            warnings.append(f"Table extraction via pdfplumber skipped: {exc}")

        combined_text = "\n\n".join(text_parts)
        combined_tables = "\n\n".join(table_parts)
        if combined_tables:
            combined_text = (combined_text + "\n\n### Extracted Tables\n" + combined_tables).strip()

        return {
            "raw_text": combined_text,
            "tables_markdown": combined_tables,
            "vision_images": vision_images,
            "page_count": page_count,
            "is_scanned": is_scanned,
            "warnings": warnings,
        }

    if ext in ALLOWED_IMAGE_EXTS:
        img_bytes = path.read_bytes()
        try:
            vision_images.append(_image_bytes_to_base64_jpeg(img_bytes, max_dim=1800))
        except Exception as exc:
            if ext in {".heic", ".heif"}:
                warnings.append(
                    "HEIC/HEIF image decoding requires `pillow-heif`. Convert to JPG/PNG or install pillow-heif."
                )
            else:
                warnings.append(f"Could not decode image for vision extraction: {exc}")

        ocr_text = _try_local_ocr(img_bytes)
        if not ocr_text:
            is_scanned = True

        return {
            "raw_text": ocr_text,
            "tables_markdown": "",
            "vision_images": vision_images,
            "page_count": 1,
            "is_scanned": is_scanned,
            "warnings": warnings,
        }

    raise ValueError(f"Unsupported file format: {ext}")


# --- Heuristic Fallback Extractor (Zero-API / Offline Safety Net) ---

_METRIC_PATTERNS: list[tuple[str, list[str]]] = [
    ("weight_kg", [r"\bweight\b[^\d]{0,12}(\d{2,3}(?:\.\d+)?)\s*(?:kg)?", r"وزن[^\d]{0,10}(\d{2,3}(?:\.\d+)?)"]),
    ("height_cm", [r"\bheight\b[^\d]{0,12}(\d{3}(?:\.\d+)?)\s*(?:cm)?", r"قد[^\d]{0,10}(\d{3}(?:\.\d+)?)"]),
    ("bmi", [r"\bbmi\b[^\d]{0,12}(\d{1,2}(?:\.\d+)?)", r"body\s*mass\s*index[^\d]{0,12}(\d{1,2}(?:\.\d+)?)"]),
    ("body_fat_pct", [r"(?:pbf|body\s*fat\s*(?:percentage|%|percent)?|percent\s*body\s*fat)[^\d]{0,15}(\d{1,2}(?:\.\d+)?)", r"درصد\s*چربی[^\d]{0,10}(\d{1,2}(?:\.\d+)?)"]),
    ("body_fat_mass_kg", [r"(?:body\s*fat\s*mass|bfm)[^\d]{0,12}(\d{1,3}(?:\.\d+)?)", r"توده\s*چربی[^\d]{0,10}(\d{1,3}(?:\.\d+)?)"]),
    ("skeletal_muscle_kg", [r"(?:smm|skeletal\s*muscle\s*mass)[^\d]{0,15}(\d{1,2}(?:\.\d+)?)", r"توده\s*عضلانی[^\d]{0,10}(\d{1,2}(?:\.\d+)?)"]),
    ("lean_body_mass_kg", [r"(?:lbm|lean\s*body\s*mass|fat\s*free\s*mass|ffm)[^\d]{0,15}(\d{2,3}(?:\.\d+)?)"]),
    ("visceral_fat_level", [r"visceral\s*fat(?:\s*level)?[^\d]{0,15}(\d{1,2}(?:\.\d+)?)", r"چربی\s*احشایی[^\d]{0,10}(\d{1,2}(?:\.\d+)?)"]),
    ("bmr_kcal", [r"(?:bmr|basal\s*metabolic\s*rate)[^\d]{0,15}(\d{3,4}(?:\.\d+)?)"]),
    ("total_body_water_l", [r"(?:tbw|total\s*body\s*water)[^\d]{0,15}(\d{2}(?:\.\d+)?)"]),
    ("protein_kg", [r"\bprotein\b[^\d]{0,12}(\d{1,2}(?:\.\d+)?)\s*kg"]),
    ("mineral_kg", [r"\bminerals?\b[^\d]{0,12}(\d(?:\.\d+)?)\s*kg"]),
    ("inbody_score", [r"inbody\s*score[^\d]{0,12}(\d{2,3})"]),
    ("waist_hip_ratio", [r"(?:whr|waist[- ]?hip\s*ratio)[^\d]{0,12}(0\.\d{2}|1\.\d{2})"]),
    ("target_weight_kg", [r"target\s*weight[^\d]{0,12}(\d{2,3}(?:\.\d+)?)"]),
    ("fat_control_kg", [r"fat\s*control[^\d\-+]{0,12}([-+]?\d{1,2}(?:\.\d+)?)"]),
    ("muscle_control_kg", [r"muscle\s*control[^\d\-+]{0,12}([-+]?\d{1,2}(?:\.\d+)?)"]),
    ("resting_hr_bpm", [r"(?:resting\s*(?:hr|heart\s*rate)|pulse|rhr)[^\d]{0,12}(\d{2,3})"]),
    ("vo2_max", [r"vo2\s*max[^\d]{0,12}(\d{2}(?:\.\d+)?)"]),
]

_LAB_LINE_REGEX = re.compile(
    r"^\s*([A-Za-z][A-Za-z0-9\-\s/\(\)]{1,32}?)\s*[:\|]\s*(\d+(?:\.\d+)?)\s*([a-zA-Z%/µμ0-9\^]+)?(?:\s*[\(\[]?([\d\.]+\s*[-–]\s*[\d\.]+)[\)\]]?)?",
    re.MULTILINE,
)


def _heuristic_extract(raw_text: str, doc_type: str, default_date: str) -> ExtractedDocumentSchema:
    """Extract common InBody and blood lab metrics directly via regex when LLM is unavailable."""
    trans = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    text = (raw_text or "").translate(trans)

    metrics: dict[str, Any] = {}
    for field_name, patterns in _METRIC_PATTERNS:
        for pat in patterns:
            m = re.search(pat, text, flags=re.IGNORECASE)
            if m and m.groups():
                val = _to_float(m.group(1))
                if val is not None:
                    metrics[field_name] = val
                    break

    # Blood pressure e.g. 120/80
    bp_match = re.search(r"(?:bp|blood\s*pressure)[^\d]{0,12}(\d{2,3})\s*/\s*(\d{2,3})", text, flags=re.IGNORECASE)
    if bp_match:
        metrics["blood_pressure_sys"] = float(bp_match.group(1))
        metrics["blood_pressure_dia"] = float(bp_match.group(2))

    # Compute BMI if weight & height found without explicit BMI
    if "bmi" not in metrics and metrics.get("weight_kg") and metrics.get("height_cm"):
        hm = metrics["height_cm"] / 100.0
        if hm > 0.5:
            metrics["bmi"] = round(metrics["weight_kg"] / (hm * hm), 2)

    # Extract known lab markers from colon/pipe delimited lines
    labs: list[LabMarkerSchema] = []
    seen_keys: set[str] = set()
    for match in _LAB_LINE_REGEX.finditer(text):
        raw_name, raw_val, raw_unit, raw_ref = match.groups()
        clean_name = raw_name.strip()
        lower_name = clean_name.lower()
        # Only accept recognized biomarkers to prevent noisy lines becoming fake labs
        if lower_name in BIOMARKER_ALIASES or any(len(a) >= 4 and a in lower_name for a in BIOMARKER_ALIASES):
            key, category = canonicalize_biomarker(clean_name)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            val_num = _to_float(raw_val)
            status = _infer_status_from_range(val_num, raw_ref)
            labs.append(
                LabMarkerSchema(
                    marker_name=clean_name,
                    value_numeric=val_num,
                    value_text=raw_val,
                    unit=(raw_unit or "").strip() or None,
                    reference_range=(raw_ref or "").strip() or None,
                    status=status,
                    category=category,
                )
            )

    detected_date = _normalize_date(text) or default_date
    found_parts = []
    if metrics:
        found_parts.append(f"{len(metrics)} body composition metrics")
    if labs:
        found_parts.append(f"{len(labs)} lab biomarkers")

    summary = (
        f"Structured text parsing extracted {', '.join(found_parts)} from the uploaded document. "
        "Please review and edit any missing values before regenerating plans."
        if found_parts
        else "Document uploaded and indexed as raw text. Review or add metrics manually to enrich longitudinal charts."
    )

    return ExtractedDocumentSchema(
        report_type=doc_type,
        report_date=detected_date,
        summary=summary,
        body_metrics=BodyMetricsSchema(**metrics),
        lab_results=labs,
        confidence="heuristic",
    )


def _infer_status_from_range(value: Optional[float], ref_range: Optional[str]) -> str:
    if value is None or not ref_range:
        return "unknown"
    m = re.search(r"(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)", ref_range)
    if not m:
        return "unknown"
    low, high = float(m.group(1)), float(m.group(2))
    if value < low:
        return "low"
    if value > high:
        return "high"
    return "normal"


# --- LLM Extraction Prompt Builder ---

def _build_extraction_prompt(doc_type: str, raw_text: str, default_date: str) -> str:
    return f"""You are a medical & body-composition data extraction specialist.
Analyze the attached health report ({doc_type}) image(s) and/or extracted text carefully.
Extract ALL measurable values accurately without fabricating or guessing any missing number (use null if absent).

Return ONLY a single valid JSON object matching this exact schema:
{{
  "report_type": "{doc_type}",
  "report_date": "YYYY-MM-DD or null",
  "summary": "2-4 clear sentences summarizing the key findings, strengths, and any flags",
  "body_metrics": {{
    "weight_kg": number|null,
    "height_cm": number|null,
    "bmi": number|null,
    "body_fat_pct": number|null,
    "body_fat_mass_kg": number|null,
    "skeletal_muscle_kg": number|null,
    "lean_body_mass_kg": number|null,
    "visceral_fat_level": number|null,
    "bmr_kcal": number|null,
    "total_body_water_l": number|null,
    "body_water_pct": number|null,
    "protein_kg": number|null,
    "mineral_kg": number|null,
    "inbody_score": number|null,
    "waist_hip_ratio": number|null,
    "target_weight_kg": number|null,
    "fat_control_kg": number|null,
    "muscle_control_kg": number|null,
    "resting_hr_bpm": number|null,
    "blood_pressure_sys": number|null,
    "blood_pressure_dia": number|null,
    "vo2_max": number|null
  }},
  "lab_results": [
    {{
      "marker_name": "string",
      "value_numeric": number|null,
      "value_text": "string",
      "unit": "string|null",
      "reference_range": "string|null",
      "status": "normal|low|high|borderline|unknown",
      "category": "Metabolic|Lipid Panel|CBC / Blood|Iron & Endurance|Vitamins & Minerals|Thyroid|Kidney|Liver|Inflammation|Electrolytes|Hormones|Recovery|General",
      "notes": "string|null"
    }}
  ],
  "segmental_analysis": {{
    "right_arm": "string or object if present",
    "left_arm": "string or object if present",
    "trunk": "string or object if present",
    "right_leg": "string or object if present",
    "left_leg": "string or object if present"
  }},
  "clinical_notes": ["important diagnoses, physician notes, allergies, or observations"],
  "extra_metrics": {{ "any_other_labeled_metric": "value and unit" }},
  "confidence": "high|medium|low"
}}

Fallback report_date if not visible inside document: "{default_date}".
Extracted raw text & tables (may be empty for scanned sheets or images):
\"\"\"
{(raw_text or '')[:10000]}
\"\"\""""


def run_structured_extraction(
    file_path: str,
    doc_type: str = "inbody",
    report_date: Optional[str] = None,
) -> dict[str, Any]:
    """Full extraction pipeline: PDF/Image parse → Vision/Text LLM → Pydantic validation → Heuristic fallback."""
    if doc_type not in VALID_DOC_TYPES:
        doc_type = "other"
    default_date = _normalize_date(report_date) or datetime.now().strftime("%Y-%m-%d")

    parsed = extract_content_from_file(file_path)
    raw_text = parsed["raw_text"]
    vision_images = parsed["vision_images"]
    warnings: list[str] = list(parsed["warnings"])

    extracted: Optional[ExtractedDocumentSchema] = None
    extraction_method = "none"
    extraction_status = "partial"

    prompt = _build_extraction_prompt(doc_type, raw_text, default_date)

    # Attempt LLM extraction if configured
    if llm_service.is_configured():
        try:
            if vision_images:
                raw_json = llm_service.invoke_vision_json(
                    prompt=prompt,
                    images=vision_images,
                    system_prompt="Extract clinical and InBody metrics accurately into strict JSON only.",
                    temperature=0.05,
                )
                extraction_method = "vision_llm"
            elif raw_text:
                raw_response = llm_service.invoke_text(
                    prompt=prompt,
                    system_prompt="Extract clinical and InBody metrics accurately into strict JSON only.",
                    role="default",
                    temperature=0.05,
                )
                from Utils.llm_service import extract_json_from_text
                raw_json = extract_json_from_text(raw_response)
                extraction_method = "text_llm"
            else:
                raw_json = {}

            if raw_json:
                extracted = ExtractedDocumentSchema.model_validate(raw_json)
                extracted.report_type = doc_type
                extracted.report_date = _normalize_date(extracted.report_date) or default_date
                # Derive BMI if missing
                bm = extracted.body_metrics
                if bm.bmi is None and bm.weight_kg and bm.height_cm and bm.height_cm > 50:
                    hm = bm.height_cm / 100.0
                    bm.bmi = round(bm.weight_kg / (hm * hm), 2)
                # Auto-fill lab status from ref range when model returns unknown
                for lab in extracted.lab_results:
                    if lab.status == "unknown":
                        lab.status = _infer_status_from_range(lab.value_numeric, lab.reference_range)
                extraction_status = "extracted"
        except LLMNotConfiguredError as exc:
            warnings.append(str(exc))
        except Exception as exc:
            warnings.append(f"LLM extraction failed ({type(exc).__name__}): {exc}. Falling back to heuristic parser.")
    else:
        warnings.append(
            "LLM API key is not configured. Using local structured text extraction; "
            "configure OPENROUTER_API_KEY and a vision-capable VISION_LLM_MODEL for full PDF/image extraction."
        )

    # Heuristic fallback if LLM didn't succeed
    if extracted is None:
        extracted = _heuristic_extract(raw_text, doc_type, default_date)
        has_metrics = any(v is not None for v in extracted.body_metrics.model_dump().values())
        has_labs = bool(extracted.lab_results)
        if has_metrics or has_labs:
            extraction_method = "heuristic_parser"
            extraction_status = "partial"
        elif raw_text:
            extraction_method = "raw_text_only"
            extraction_status = "partial"
        else:
            extraction_method = "stored_unparsed"
            extraction_status = "pending"

    return {
        "raw_text": raw_text,
        "extracted": extracted.model_dump(),
        "extraction_status": extraction_status,
        "extraction_method": extraction_method,
        "report_date": extracted.report_date or default_date,
        "summary": extracted.summary,
        "warnings": warnings,
        "page_count": parsed["page_count"],
    }


# --- Database Persistence ---

def _replace_linked_metrics_and_labs(
    conn,
    user_id: int,
    document_id: int,
    doc_type: str,
    recorded_date: str,
    week_label: Optional[str],
    extracted_dict: dict[str, Any],
    notes: Optional[str] = None,
) -> None:
    c = conn.cursor()
    c.execute("DELETE FROM body_metrics_history WHERE document_id = ? AND user_id = ?", (document_id, user_id))
    c.execute("DELETE FROM lab_results_history WHERE document_id = ? AND user_id = ?", (document_id, user_id))

    bm = extracted_dict.get("body_metrics") or {}
    bm_fields = [
        "weight_kg", "height_cm", "bmi", "body_fat_pct", "skeletal_muscle_kg",
        "lean_body_mass_kg", "body_fat_mass_kg", "visceral_fat_level", "bmr_kcal",
        "total_body_water_l", "body_water_pct", "protein_kg", "mineral_kg",
        "inbody_score", "waist_hip_ratio", "target_weight_kg", "fat_control_kg",
        "muscle_control_kg", "resting_hr_bpm", "blood_pressure_sys", "blood_pressure_dia",
        "vo2_max",
    ]
    cleaned_bm = {k: _to_float(bm.get(k)) for k in bm_fields}
    # Derive BMI if missing
    if cleaned_bm["bmi"] is None and cleaned_bm["weight_kg"] and cleaned_bm["height_cm"]:
        hm = cleaned_bm["height_cm"] / 100.0
        if hm > 0.5:
            cleaned_bm["bmi"] = round(cleaned_bm["weight_kg"] / (hm * hm), 2)

    has_any_metric = any(v is not None for v in cleaned_bm.values())
    extra_metrics = extracted_dict.get("extra_metrics") or {}
    segmental = extracted_dict.get("segmental_analysis") or {}
    if has_any_metric:
        extra_bundle = {}
        if segmental:
            extra_bundle["segmental_analysis"] = segmental
        if extra_metrics:
            extra_bundle["extra_metrics"] = extra_metrics
        cols = ["user_id", "document_id", "source", "recorded_date", "week_label"] + bm_fields + ["extra_metrics_json", "notes"]
        vals = [user_id, document_id, doc_type, recorded_date, week_label] + [cleaned_bm[k] for k in bm_fields] + [
            json.dumps(extra_bundle, ensure_ascii=False) if extra_bundle else None,
            notes,
        ]
        placeholders = ", ".join(["?"] * len(cols))
        c.execute(f"INSERT INTO body_metrics_history ({', '.join(cols)}) VALUES ({placeholders})", vals)

    # Save lab biomarkers
    for lab in extracted_dict.get("lab_results") or []:
        marker_name = str(lab.get("marker_name") or "").strip()
        if not marker_name:
            continue
        marker_key, inferred_cat = canonicalize_biomarker(marker_name, lab.get("category") or "General")
        val_num = _to_float(lab.get("value_numeric"))
        if val_num is None and lab.get("value_text"):
            val_num = _to_float(lab.get("value_text"))
        ref_range = (lab.get("reference_range") or "").strip() or None
        status = (lab.get("status") or "unknown").strip().lower()
        if status == "unknown":
            status = _infer_status_from_range(val_num, ref_range)
        c.execute(
            """INSERT INTO lab_results_history
               (user_id, document_id, recorded_date, marker_name, marker_key, value_numeric,
                value_text, unit, reference_range, status, category, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                user_id,
                document_id,
                recorded_date,
                marker_name,
                marker_key,
                val_num,
                str(lab.get("value_text") if lab.get("value_text") is not None else (val_num if val_num is not None else "")),
                (lab.get("unit") or "").strip() or None,
                ref_range,
                status,
                lab.get("category") or inferred_cat,
                lab.get("notes"),
            ),
        )


def ingest_uploaded_document(
    user_id: int,
    file_obj: FileStorage,
    doc_type: str = "inbody",
    report_date: Optional[str] = None,
    week_label: Optional[str] = None,
    user_notes: Optional[str] = None,
) -> dict[str, Any]:
    """Validate, store, extract structured health data, persist history, and return doc record."""
    if doc_type not in VALID_DOC_TYPES:
        doc_type = "other"

    saved = save_uploaded_file(file_obj, user_id)
    extraction = run_structured_extraction(
        file_path=saved["stored_path"],
        doc_type=doc_type,
        report_date=report_date,
    )

    final_date = _normalize_date(report_date) or extraction["report_date"] or datetime.now().strftime("%Y-%m-%d")
    auto_week = week_label.strip() if week_label and week_label.strip() else _derive_week_label(final_date)

    extracted_dict = extraction["extracted"]
    extracted_dict["report_date"] = final_date

    with db_session() as conn:
        c = conn.cursor()
        c.execute(
            """INSERT INTO health_documents
               (user_id, doc_type, original_filename, stored_path, mime_type, file_size, file_hash,
                report_date, week_label, user_notes, extraction_status, extraction_method,
                raw_text, extracted_summary, extracted_json, warnings_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                user_id,
                doc_type,
                saved["original_filename"],
                saved["stored_path"],
                saved["mime_type"],
                saved["file_size"],
                saved["file_hash"],
                final_date,
                auto_week,
                (user_notes or "").strip() or None,
                extraction["extraction_status"],
                extraction["extraction_method"],
                extraction["raw_text"],
                extraction["summary"],
                json.dumps(extracted_dict, ensure_ascii=False),
                json.dumps(extraction["warnings"], ensure_ascii=False),
            ),
        )
        doc_id = c.lastrowid

        _replace_linked_metrics_and_labs(
            conn=conn,
            user_id=user_id,
            document_id=doc_id,
            doc_type=doc_type,
            recorded_date=final_date,
            week_label=auto_week,
            extracted_dict=extracted_dict,
            notes=(user_notes or "").strip() or None,
        )

    return get_document_detail(user_id, doc_id)  # type: ignore[return-value]


def _derive_week_label(iso_date: str) -> str:
    try:
        dt = datetime.strptime(iso_date, "%Y-%m-%d")
        iso_year, iso_week, _ = dt.isocalendar()
        return f"{iso_year}-W{iso_week:02d}"
    except ValueError:
        return datetime.now().strftime("%Y-W%W")


def get_user_documents(user_id: int) -> list[dict[str, Any]]:
    with db_session() as conn:
        c = conn.cursor()
        c.execute(
            """SELECT id, user_id, doc_type, original_filename, mime_type, file_size,
                      report_date, week_label, user_notes, extraction_status, extraction_method,
                      extracted_summary, extracted_json, warnings_json, chunk_count,
                      created_at, updated_at
               FROM health_documents
               WHERE user_id = ?
               ORDER BY report_date DESC, id DESC""",
            (user_id,),
        )
        docs = []
        for row in c.fetchall():
            item = dict(row)
            extracted = _safe_json_loads(item.pop("extracted_json", None), {})
            item["warnings"] = _safe_json_loads(item.pop("warnings_json", None), [])
            item["metrics_count"] = sum(
                1 for v in (extracted.get("body_metrics") or {}).values() if v is not None
            )
            item["labs_count"] = len(extracted.get("lab_results") or [])
            item["body_metrics"] = extracted.get("body_metrics") or {}
            docs.append(item)
        return docs


def get_document_detail(user_id: int, doc_id: int) -> Optional[dict[str, Any]]:
    with db_session() as conn:
        c = conn.cursor()
        c.execute(
            "SELECT * FROM health_documents WHERE id = ? AND user_id = ?",
            (doc_id, user_id),
        )
        row = c.fetchone()
        if not row:
            return None
        doc = dict(row)
        doc.pop("stored_path", None)
        doc["extracted_data"] = _safe_json_loads(doc.pop("extracted_json", None), {})
        doc["warnings"] = _safe_json_loads(doc.pop("warnings_json", None), [])

        c.execute(
            "SELECT * FROM body_metrics_history WHERE document_id = ? AND user_id = ?",
            (doc_id, user_id),
        )
        metric_row = c.fetchone()
        doc["body_metrics_record"] = dict(metric_row) if metric_row else None

        c.execute(
            "SELECT * FROM lab_results_history WHERE document_id = ? AND user_id = ? ORDER BY category, marker_name",
            (doc_id, user_id),
        )
        doc["lab_records"] = [dict(r) for r in c.fetchall()]
        doc["labs_count"] = len(doc["lab_records"])
        doc["metrics_count"] = sum(
            1 for v in (doc["extracted_data"].get("body_metrics") or {}).values() if v is not None
        )
        return doc


def update_document_data(
    user_id: int,
    doc_id: int,
    payload: dict[str, Any],
) -> Optional[dict[str, Any]]:
    """Allow users to verify/correct extracted metrics, lab values, dates, and notes."""
    with db_session() as conn:
        c = conn.cursor()
        c.execute("SELECT * FROM health_documents WHERE id = ? AND user_id = ?", (doc_id, user_id))
        row = c.fetchone()
        if not row:
            return None

        current_extracted = _safe_json_loads(row["extracted_json"], {})
        report_date = _normalize_date(payload.get("report_date")) or row["report_date"]
        week_label = (payload.get("week_label") or row["week_label"] or _derive_week_label(report_date)).strip()
        user_notes = payload.get("user_notes") if "user_notes" in payload else row["user_notes"]
        doc_type = payload.get("doc_type") if payload.get("doc_type") in VALID_DOC_TYPES else row["doc_type"]
        summary = payload.get("extracted_summary") if "extracted_summary" in payload else row["extracted_summary"]

        if "body_metrics" in payload and isinstance(payload["body_metrics"], dict):
            current_extracted["body_metrics"] = BodyMetricsSchema(**payload["body_metrics"]).model_dump()
        if "lab_results" in payload and isinstance(payload["lab_results"], list):
            validated_labs = []
            for lab in payload["lab_results"]:
                if isinstance(lab, dict) and str(lab.get("marker_name") or "").strip():
                    validated_labs.append(LabMarkerSchema(**lab).model_dump())
            current_extracted["lab_results"] = validated_labs
        if "clinical_notes" in payload and isinstance(payload["clinical_notes"], list):
            current_extracted["clinical_notes"] = [str(n).strip() for n in payload["clinical_notes"] if str(n).strip()]

        current_extracted["report_date"] = report_date
        current_extracted["summary"] = summary or current_extracted.get("summary", "")

        c.execute(
            """UPDATE health_documents
               SET doc_type = ?, report_date = ?, week_label = ?, user_notes = ?,
                   extracted_summary = ?, extracted_json = ?, extraction_status = 'verified',
                   updated_at = CURRENT_TIMESTAMP
               WHERE id = ? AND user_id = ?""",
            (
                doc_type,
                report_date,
                week_label,
                user_notes,
                current_extracted["summary"],
                json.dumps(current_extracted, ensure_ascii=False),
                doc_id,
                user_id,
            ),
        )

        _replace_linked_metrics_and_labs(
            conn=conn,
            user_id=user_id,
            document_id=doc_id,
            doc_type=doc_type,
            recorded_date=report_date,
            week_label=week_label,
            extracted_dict=current_extracted,
            notes=user_notes,
        )

    return get_document_detail(user_id, doc_id)


def reprocess_document(user_id: int, doc_id: int) -> Optional[dict[str, Any]]:
    """Re-run PDF/Image + LLM extraction on an already-uploaded file."""
    with db_session() as conn:
        c = conn.cursor()
        c.execute("SELECT * FROM health_documents WHERE id = ? AND user_id = ?", (doc_id, user_id))
        row = c.fetchone()
        if not row:
            return None
        stored_path = row["stored_path"]
        doc_type = row["doc_type"]
        report_date = row["report_date"]
        week_label = row["week_label"]
        user_notes = row["user_notes"]

    if not Path(stored_path).exists():
        raise FileNotFoundError("The original uploaded file is no longer present on disk.")

    extraction = run_structured_extraction(stored_path, doc_type=doc_type, report_date=report_date)
    extracted_dict = extraction["extracted"]
    final_date = report_date or extraction["report_date"]
    extracted_dict["report_date"] = final_date

    with db_session() as conn:
        c = conn.cursor()
        c.execute(
            """UPDATE health_documents
               SET extraction_status = ?, extraction_method = ?, raw_text = ?,
                   extracted_summary = ?, extracted_json = ?, warnings_json = ?,
                   updated_at = CURRENT_TIMESTAMP
               WHERE id = ? AND user_id = ?""",
            (
                extraction["extraction_status"],
                extraction["extraction_method"],
                extraction["raw_text"],
                extraction["summary"],
                json.dumps(extracted_dict, ensure_ascii=False),
                json.dumps(extraction["warnings"], ensure_ascii=False),
                doc_id,
                user_id,
            ),
        )
        _replace_linked_metrics_and_labs(
            conn=conn,
            user_id=user_id,
            document_id=doc_id,
            doc_type=doc_type,
            recorded_date=final_date,
            week_label=week_label,
            extracted_dict=extracted_dict,
            notes=user_notes,
        )

    return get_document_detail(user_id, doc_id)


def delete_document(user_id: int, doc_id: int) -> bool:
    with db_session() as conn:
        c = conn.cursor()
        c.execute("SELECT stored_path FROM health_documents WHERE id = ? AND user_id = ?", (doc_id, user_id))
        row = c.fetchone()
        if not row:
            return False
        stored_path = row["stored_path"]
        c.execute("DELETE FROM health_documents WHERE id = ? AND user_id = ?", (doc_id, user_id))

    # Best-effort file deletion after DB commit
    try:
        p = Path(stored_path)
        if p.exists():
            p.unlink()
    except OSError:
        pass
    return True


def _safe_json_loads(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return default
