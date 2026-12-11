"""
file_processor.py
Validates uploaded study materials, stores them safely outside the web root,
extracts readable text across supported formats (PDF, DOCX, PPTX, TXT, CSV, XLSX),
and provides clear guidance for legacy DOC/PPT/XLS or unsupported file formats.
"""

import csv
import io
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
import zlib

from database import get_connection, utc_now_iso

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPLOAD_DIR = os.path.join(BASE_DIR, "instance", "uploads")
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB limit

SUPPORTED_DIRECT_EXTS = {".pdf", ".docx", ".pptx", ".txt", ".csv", ".xlsx"}
LEGACY_OFFICE_EXTS = {".doc", ".ppt", ".xls"}
ALL_ALLOWED_EXTS = SUPPORTED_DIRECT_EXTS | LEGACY_OFFICE_EXTS


def sanitize_filename(filename):
    """Strip directory paths and replace unsafe characters in a filename."""
    base = os.path.basename((filename or "").strip())
    if not base:
        return ""
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    return cleaned[:120]


def validate_and_save_upload(filename, file_bytes, upload_dir=None):
    """
    Validate extension, file size, and sanitize filename before saving
    strictly inside the confined uploads directory.
    """
    clean_name = sanitize_filename(filename)
    if not clean_name or "." not in clean_name:
        raise ValueError("Invalid filename. Please upload a file with a valid extension.")

    ext = os.path.splitext(clean_name)[1].lower()
    if ext not in ALL_ALLOWED_EXTS:
        allowed_list = ", ".join(sorted(ALL_ALLOWED_EXTS))
        raise ValueError(
            f"Unsupported file format '{ext}'. Supported formats: {allowed_list}."
        )

    if not file_bytes or len(file_bytes) == 0:
        raise ValueError("The uploaded file is empty.")

    if len(file_bytes) > MAX_UPLOAD_BYTES:
        raise ValueError("File exceeds maximum allowed size of 5 MB.")

    target_dir = os.path.realpath(upload_dir or UPLOAD_DIR)
    try:
        os.makedirs(target_dir, exist_ok=True)
        if not os.access(target_dir, os.W_OK):
            raise PermissionError("Upload directory not writable")
    except OSError:
        target_dir = os.path.realpath(os.path.join(tempfile.gettempdir(), "graminsms_uploads"))
        os.makedirs(target_dir, exist_ok=True)

    saved_name = f"{secrets.token_hex(8)}_{clean_name}"
    dest_path = os.path.realpath(os.path.join(target_dir, saved_name))
    if not dest_path.startswith(target_dir + os.sep):
        raise ValueError("Unsafe file path rejected.")

    with open(dest_path, "wb") as f:
        f.write(file_bytes)

    return {
        "original_filename": clean_name,
        "saved_filename": saved_name,
        "file_path": dest_path,
        "ext": ext,
        "size_bytes": len(file_bytes),
    }


def extract_text_from_file(file_path, ext):
    """
    Extract readable text from a validated file path.
    Returns (extracted_text, extraction_method).
    Raises ValueError with an actionable message if extraction fails.
    """
    ext = ext.lower()

    if ext == ".txt":
        return _extract_txt(file_path)
    if ext == ".csv":
        return _extract_csv(file_path)
    if ext == ".docx":
        return _extract_docx(file_path)
    if ext == ".pptx":
        return _extract_pptx(file_path)
    if ext == ".xlsx":
        return _extract_xlsx(file_path)
    if ext == ".pdf":
        return _extract_pdf(file_path)
    if ext in LEGACY_OFFICE_EXTS:
        return _extract_legacy_office(file_path, ext)

    raise ValueError(f"Unsupported file format '{ext}'.")


def _extract_txt(file_path):
    with open(file_path, "rb") as f:
        raw = f.read()
    for enc in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            text = raw.decode(enc)
            if text.strip():
                return text.strip(), f"plain_text ({enc})"
        except UnicodeDecodeError:
            continue
    raise ValueError("Could not decode TXT file as readable text.")


def _extract_csv(file_path):
    with open(file_path, "rb") as f:
        raw = f.read()
    text_data = raw.decode("utf-8-sig", errors="replace")
    reader = list(csv.reader(io.StringIO(text_data)))
    if not reader:
        raise ValueError("CSV file contains no rows.")

    headers = [h.strip() for h in reader[0]]
    lines = []
    if len(reader) > 1 and any(headers):
        for row in reader[1:]:
            if not any(cell.strip() for cell in row):
                continue
            pairs = []
            for idx, val in enumerate(row):
                v = val.strip()
                if not v:
                    continue
                col = headers[idx] if idx < len(headers) and headers[idx] else f"Column {idx + 1}"
                pairs.append(f"{col} is {v}")
            if pairs:
                lines.append(", ".join(pairs) + ".")
    else:
        for row in reader:
            cleaned = [c.strip() for c in row if c.strip()]
            if cleaned:
                lines.append(" - ".join(cleaned) + ".")

    result = "\n".join(lines).strip()
    if not result:
        raise ValueError("CSV file has no readable cell values.")
    return result, "csv_reader"


def _extract_docx(file_path):
    # Try python-docx if installed
    try:
        import docx  # type: ignore

        doc = docx.Document(file_path)
        parts = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells if c.text and c.text.strip()]
                if cells:
                    parts.append(" - ".join(cells))
        combined = "\n".join(parts).strip()
        if combined:
            return combined, "python-docx"
    except ImportError:
        pass
    except Exception as exc:
        raise ValueError(f"Failed to read DOCX file: {exc}")

    # Pure-Python ZIP + XML extraction fallback
    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            if "word/document.xml" not in zf.namelist():
                raise ValueError("Invalid DOCX archive: missing word/document.xml.")
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        paragraphs = []
        for p in root.iter():
            if p.tag.endswith("}p"):
                texts = [t.text for t in p.iter() if t.tag.endswith("}t") and t.text]
                line = "".join(texts).strip()
                if line:
                    paragraphs.append(line)
        combined = "\n".join(paragraphs).strip()
        if not combined:
            raise ValueError("DOCX file contains no readable text.")
        return combined, "docx_xml_extractor"
    except zipfile.BadZipFile:
        raise ValueError("Uploaded DOCX file is corrupted or not a valid DOCX archive.")


def _extract_pptx(file_path):
    # Try python-pptx if installed
    try:
        import pptx  # type: ignore

        prs = pptx.Presentation(file_path)
        slides_text = []
        for idx, slide in enumerate(prs.slides, start=1):
            items = []
            for shape in slide.shapes:
                if hasattr(shape, "text") and shape.text:
                    items.append(shape.text.strip())
            if items:
                slides_text.append(f"Slide {idx}: " + " ".join(items))
        combined = "\n".join(slides_text).strip()
        if combined:
            return combined, "python-pptx"
    except ImportError:
        pass
    except Exception as exc:
        raise ValueError(f"Failed to read PPTX file: {exc}")

    # Pure-Python ZIP + XML extraction fallback
    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            slide_files = sorted(
                [name for name in zf.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", name)],
                key=lambda s: int(re.search(r"(\d+)", s).group(1)),
            )
            if not slide_files:
                raise ValueError("Invalid PPTX archive: no slides found.")
            slides_text = []
            for sname in slide_files:
                root = ET.fromstring(zf.read(sname))
                texts = [t.text.strip() for t in root.iter() if t.tag.endswith("}t") and t.text and t.text.strip()]
                if texts:
                    slides_text.append(" ".join(texts))
        combined = "\n".join(slides_text).strip()
        if not combined:
            raise ValueError("PPTX presentation contains no readable slide text.")
        return combined, "pptx_xml_extractor"
    except zipfile.BadZipFile:
        raise ValueError("Uploaded PPTX file is corrupted or not a valid PPTX archive.")


def _extract_xlsx(file_path):
    # Try openpyxl if installed
    try:
        import openpyxl  # type: ignore

        wb = openpyxl.load_workbook(file_path, data_only=True, read_only=True)
        lines = []
        for sheet in wb.worksheets:
            rows = list(sheet.iter_rows(values_only=True))
            if not rows:
                continue
            headers = [str(c).strip() if c is not None else "" for c in rows[0]]
            for row in rows[1:]:
                pairs = []
                for idx, val in enumerate(row):
                    if val is None or str(val).strip() == "":
                        continue
                    col = headers[idx] if idx < len(headers) and headers[idx] else f"Column {idx + 1}"
                    pairs.append(f"{col} is {str(val).strip()}")
                if pairs:
                    lines.append(", ".join(pairs) + ".")
        combined = "\n".join(lines).strip()
        if combined:
            return combined, "openpyxl"
    except ImportError:
        pass
    except Exception as exc:
        raise ValueError(f"Failed to read XLSX file: {exc}")

    # Pure-Python ZIP + XML extraction fallback
    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            shared = []
            if "xl/sharedStrings.xml" in zf.namelist():
                s_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in s_root.iter():
                    if si.tag.endswith("}si"):
                        parts = [t.text for t in si.iter() if t.tag.endswith("}t") and t.text]
                        shared.append("".join(parts))

            sheet_names = sorted(
                [n for n in zf.namelist() if re.match(r"^xl/worksheets/sheet\d+\.xml$", n)]
            )
            if not sheet_names:
                raise ValueError("Invalid XLSX file: no worksheet XML found.")

            all_rows = []
            for sname in sheet_names:
                root = ET.fromstring(zf.read(sname))
                for row_el in root.iter():
                    if row_el.tag.endswith("}row"):
                        row_vals = []
                        for c_el in row_el:
                            if not c_el.tag.endswith("}c"):
                                continue
                            c_type = c_el.attrib.get("t", "")
                            val = ""
                            for child in c_el:
                                if child.tag.endswith("}v") and child.text is not None:
                                    if c_type == "s":
                                        idx = int(child.text)
                                        val = shared[idx] if 0 <= idx < len(shared) else ""
                                    else:
                                        val = child.text
                                elif child.tag.endswith("}is"):
                                    val = "".join(t.text for t in child.iter() if t.tag.endswith("}t") and t.text)
                            row_vals.append(val.strip())
                        if any(row_vals):
                            all_rows.append(row_vals)

        if not all_rows:
            raise ValueError("XLSX spreadsheet contains no readable rows.")

        headers = all_rows[0]
        lines = []
        if len(all_rows) > 1:
            for row in all_rows[1:]:
                pairs = []
                for idx, val in enumerate(row):
                    if not val:
                        continue
                    col = headers[idx] if idx < len(headers) and headers[idx] else f"Column {idx + 1}"
                    pairs.append(f"{col} is {val}")
                if pairs:
                    lines.append(", ".join(pairs) + ".")
        else:
            lines.append(" - ".join([c for c in headers if c]) + ".")

        return "\n".join(lines).strip(), "xlsx_xml_extractor"
    except zipfile.BadZipFile:
        raise ValueError("Uploaded XLSX file is corrupted or not a valid XLSX archive.")


def _extract_pdf(file_path):
    # Try PyMuPDF (fitz) if installed
    try:
        import fitz  # type: ignore

        doc = fitz.open(file_path)
        pages = [page.get_text("text").strip() for page in doc]
        combined = "\n".join([p for p in pages if p]).strip()
        if combined and len(combined) >= 20:
            return combined, "PyMuPDF"
    except ImportError:
        pass
    except Exception as exc:
        raise ValueError(f"Failed to read PDF with PyMuPDF: {exc}")

    # Pure-Python PDF text stream extractor fallback
    with open(file_path, "rb") as f:
        raw = f.read()

    if b"%PDF" not in raw[:1024]:
        raise ValueError("Uploaded file is not a valid PDF document.")

    extracted_chunks = []

    # Find uncompressed or FlateDecode streams
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.DOTALL):
        stream_data = match.group(1)
        candidates = [stream_data]
        try:
            candidates.insert(0, zlib.decompress(stream_data))
        except Exception:
            pass

        for data in candidates:
            # Extract PDF literal strings inside Tj / TJ text operators
            if b"Tj" in data or b"TJ" in data or b"BT" in data:
                literals = re.findall(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*(?:Tj|'|\"|,|\])", data)
                if not literals:
                    literals = re.findall(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)", data)
                decoded = []
                for lit in literals:
                    s = (
                        lit.replace(rb"\(", b"(")
                        .replace(rb"\)", b")")
                        .replace(rb"\\", b"\\")
                        .replace(rb"\n", b" ")
                        .replace(rb"\r", b" ")
                    )
                    txt = s.decode("latin-1", errors="ignore").strip()
                    if txt and any(ch.isalpha() for ch in txt):
                        decoded.append(txt)
                if decoded:
                    extracted_chunks.append(" ".join(decoded))
                    break

    combined = "\n".join(extracted_chunks).strip()
    if len(combined) < 25:
        raise ValueError(
            "Could not extract readable text from this PDF. It may be scanned, image-only, "
            "or use compressed font encodings. Please upload a text-based PDF, DOCX, PPTX, or TXT file."
        )
    return combined, "pdf_stream_extractor"


def _extract_legacy_office(file_path, ext):
    """Attempt conversion via LibreOffice if available; otherwise return clear instructions."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    target_map = {".doc": ("docx", ".docx"), ".ppt": ("pptx", ".pptx"), ".xls": ("xlsx", ".xlsx")}
    out_fmt, out_ext = target_map[ext]

    if not soffice:
        raise ValueError(
            f"Legacy '{ext}' files require LibreOffice for automatic conversion, which is not installed "
            f"on this server. Please save your file as '{out_ext}' (or .txt/.csv) and upload again."
        )

    with tempfile.TemporaryDirectory() as tmp_dir:
        proc = subprocess.run(
            [soffice, "--headless", "--convert-to", out_fmt, "--outdir", tmp_dir, file_path],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if proc.returncode != 0:
            raise ValueError(
                f"Could not convert legacy '{ext}' file automatically. Please save it as '{out_ext}' and upload again."
            )
        converted = [os.path.join(tmp_dir, f) for f in os.listdir(tmp_dir) if f.lower().endswith(out_ext)]
        if not converted:
            raise ValueError(f"Conversion of '{ext}' produced no output. Please convert to '{out_ext}' manually.")
        text, method = extract_text_from_file(converted[0], out_ext)
        return text, f"libreoffice_converted->{method}"


def record_uploaded_material(
    teacher_id,
    quiz_id,
    original_filename,
    saved_filename,
    file_type,
    file_size_bytes,
    extracted_char_count,
    extraction_method,
    db_path=None,
):
    """Persist metadata about a processed study material upload in SQLite."""
    conn = get_connection(db_path)
    try:
        cur = conn.execute(
            """
            INSERT INTO uploaded_materials (
                teacher_id, quiz_id, original_filename, saved_filename,
                file_type, file_size_bytes, extracted_char_count, extraction_method, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                teacher_id,
                quiz_id,
                original_filename,
                saved_filename,
                file_type,
                file_size_bytes,
                extracted_char_count,
                extraction_method,
                utc_now_iso(),
            ),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()
