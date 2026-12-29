"""
RetractGuard PDF Document Processing & Metadata Verification Module
Extracts DOI, title, authors, journal, abstract, publication year/date, and references
from uploaded PDF research papers using PyMuPDF, with optional
OCR fallback for scanned PDFs, secure file validation, path traversal protection,
and Crossref/OpenAlex verification & title-based candidate matching.
"""

import os
import re
import time
import uuid
import difflib
import logging
from datetime import date
from typing import Dict, List, Optional, Tuple, Any

import pymupdf
from werkzeug.utils import secure_filename

from src.config import MAX_UPLOAD_BYTES, ALLOWED_UPLOAD_EXTENSIONS, UPLOADS_DIR
from src.data_pipeline import (
    DOI_EXTRACT_PATTERN,
    build_publication_metadata,
    fetch_crossref_work,
    fetch_openalex_work,
    get_retraction_watch_index,
    normalize_doi,
    parse_date_safe,
    search_openalex_by_title,
    search_crossref_by_title,
)

logger = logging.getLogger("retractguard.documents")


class DocumentProcessingError(Exception):
    """Structured exception for invalid, corrupted, encrypted, or oversized PDFs."""

    def __init__(self, message: str, code: str = "document_error", status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


def sanitize_and_save_upload(
    file_storage: Any,
    upload_dir: str = UPLOADS_DIR,
    max_bytes: int = MAX_UPLOAD_BYTES,
) -> Tuple[str, str, int]:
    """
    Validate extension, size, filename safety, path-traversal containment, and PDF magic bytes.
    Returns (saved_path, original_safe_filename, size_bytes).
    """
    os.makedirs(upload_dir, exist_ok=True)
    if file_storage is None or not getattr(file_storage, "filename", ""):
        raise DocumentProcessingError("No file was provided in the upload request.", code="missing_file", status_code=400)

    raw_name = str(file_storage.filename)
    safe_name = secure_filename(raw_name) or "uploaded_paper.pdf"
    _, ext = os.path.splitext(safe_name.lower())
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise DocumentProcessingError(
            f"Unsupported file type '{ext or 'unknown'}'. Only PDF (.pdf) documents are accepted.",
            code="unsupported_file_type",
            status_code=415,
        )

    unique_name = f"{uuid.uuid4().hex}_{safe_name}"
    upload_root = os.path.realpath(upload_dir)
    dest_path = os.path.realpath(os.path.join(upload_root, unique_name))
    if not dest_path.startswith(upload_root + os.sep):
        raise DocumentProcessingError("Invalid upload destination path.", code="unsafe_path", status_code=400)

    # Stream in chunks to enforce max_bytes before exhausting memory/disk
    total_size = 0
    first_chunk = b""
    chunk_size = 64 * 1024
    try:
        with open(dest_path, "wb") as out:
            while True:
                chunk = file_storage.stream.read(chunk_size)
                if not chunk:
                    break
                if total_size == 0:
                    first_chunk = chunk[:1024]
                total_size += len(chunk)
                if total_size > max_bytes:
                    raise DocumentProcessingError(
                        f"File exceeds the maximum upload limit of {max_bytes // (1024 * 1024)} MB.",
                        code="file_too_large",
                        status_code=413,
                    )
                out.write(chunk)
    except DocumentProcessingError:
        cleanup_temp_file(dest_path)
        raise
    except Exception as exc:
        cleanup_temp_file(dest_path)
        logger.error("Could not store an upload: %s", exc)
        raise DocumentProcessingError("The file could not be saved. Please try again.", code="upload_io_error", status_code=500) from exc

    if total_size == 0:
        cleanup_temp_file(dest_path)
        raise DocumentProcessingError("Uploaded PDF file is empty (0 bytes).", code="empty_file", status_code=400)

    if b"%PDF-" not in first_chunk:
        cleanup_temp_file(dest_path)
        raise DocumentProcessingError(
            "File does not have a valid PDF header (%PDF-). Please upload a genuine PDF document.",
            code="invalid_pdf_signature",
            status_code=415,
        )

    return dest_path, safe_name, total_size


def cleanup_temp_file(path: Optional[str]) -> None:
    if path and os.path.exists(path):
        try:
            os.remove(path)
        except OSError as exc:
            logger.warning(f"Failed to clean up temporary upload {path}: {exc}")


def remove_stale_uploads(upload_dir: str = UPLOADS_DIR, max_age_seconds: int = 3600) -> int:
    """Delete temporary PDFs left behind by a crash. Only files this module named are touched."""
    removed = 0
    if not os.path.isdir(upload_dir):
        return removed
    for name in os.listdir(upload_dir):
        path = os.path.join(upload_dir, name)
        if re.match(r"^[0-9a-f]{32}_.+\.pdf$", name, re.IGNORECASE) and time.time() - os.path.getmtime(path) > max_age_seconds:
            cleanup_temp_file(path)
            removed += 1
    return removed


def _attempt_ocr_on_pages(doc: pymupdf.Document, max_pages: int = 2) -> Tuple[str, bool, Optional[str]]:
    """Optional OCR fallback for scanned PDFs using pytesseract if Tesseract is installed."""
    try:
        import pytesseract
        from PIL import Image
        import io

        pytesseract.get_tesseract_version()
    except Exception:
        return "", False, "Tesseract OCR binary is not available on this host."

    texts: List[str] = []
    try:
        for i in range(min(max_pages, doc.page_count)):
            pix = doc[i].get_pixmap(dpi=200)
            img = Image.open(io.BytesIO(pix.tobytes("png")))
            texts.append(pytesseract.image_to_string(img))
        return "\n".join(texts), True, None
    except Exception as exc:
        return "", True, f"OCR execution failed: {exc}"


def _clean_text(s: Optional[str]) -> Optional[str]:
    if not s:
        return None
    cleaned = re.sub(r"\s+", " ", s).strip()
    return cleaned or None


def _is_meaningful_pdf_title(candidate: Optional[str]) -> bool:
    if not candidate:
        return False
    low = candidate.strip().lower()
    if len(low) < 8 or len(low) > 400:
        return False
    junk_prefixes = ("microsoft word", "untitled", "adobe", "latex", "arxiv:", "http://", "https://", "doi:")
    if any(low.startswith(p) for p in junk_prefixes):
        return False
    if low.endswith(".pdf") or low.endswith(".docx"):
        return False
    return True


def _extract_title_from_page1_blocks(page: pymupdf.Page) -> Optional[str]:
    """Use PyMuPDF font-size line geometry on page 1 to locate the manuscript title."""
    try:
        info = page.get_text("dict")
    except Exception:
        return None

    line_entries: List[Tuple[float, float, str]] = []
    for block in info.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = []
            for sp in line.get("spans", []):
                txt = (sp.get("text") or "").strip()
                if txt:
                    spans.append((float(sp.get("size", 0.0)), txt))
            if not spans:
                continue
            avg_size = sum(s[0] for s in spans) / len(spans)
            l_text = _clean_text(" ".join(s[1] for s in spans))
            if not l_text:
                continue
            y0 = float(line.get("bbox", [0, 9999, 0, 0])[1])
            if y0 > page.rect.height * 0.65:
                continue
            low = l_text.lower()
            if any(tok in low for tok in ("doi:", "http://", "https://", "issn", "copyright", "all rights reserved", "received:", "accepted:", "published online")):
                continue
            line_entries.append((avg_size, y0, l_text))

    if not line_entries:
        return None

    max_size = max(x[0] for x in line_entries)
    # Group consecutive top lines near max font size (stop at Abstract / Keywords / >3 lines)
    top_lines = [x for x in sorted(line_entries, key=lambda r: r[1]) if x[0] >= max_size - 0.5]
    title_parts: List[str] = []
    prev_y = None
    for _, y0, txt in top_lines:
        low = txt.lower()
        if low.startswith(("abstract", "keywords", "key words", "1. introduction", "introduction")):
            break
        if prev_y is not None and (y0 - prev_y) > 35:
            break
        title_parts.append(txt)
        prev_y = y0
        if len(title_parts) >= 3:
            break

    candidate = _clean_text(" ".join(title_parts))
    if _is_meaningful_pdf_title(candidate):
        return candidate
    for _, _, txt in sorted(line_entries, key=lambda r: (-r[0], r[1])):
        if _is_meaningful_pdf_title(txt):
            return txt
    return None


def _extract_doi_from_pdf(doc: pymupdf.Document, page1_text: str, page2_text: str) -> Optional[str]:
    """
    Extract the paper's own DOI (prioritizing header links, metadata, and top of page 1/2
    rather than DOIs appearing in the References section).
    """
    # 1. PDF metadata fields
    meta = doc.metadata or {}
    for key in ("doi", "subject", "keywords", "title"):
        val = meta.get(key)
        if val:
            m = DOI_EXTRACT_PATTERN.search(str(val))
            if m:
                nd = normalize_doi(m.group(1))
                if nd:
                    return nd

    # 2. Hyperlinks on page 1
    if doc.page_count >= 1:
        try:
            for link in doc[0].get_links():
                uri = link.get("uri") or ""
                if "doi.org/" in uri.lower():
                    nd = normalize_doi(uri)
                    if nd:
                        return nd
        except Exception:
            pass

    # 3. Text on page 1 (before any "References" heading) and page 2 header
    top_text = page1_text
    ref_split = re.split(r"\n\s*(?:References|Bibliography)\s*\n", top_text, flags=re.IGNORECASE)
    top_text = ref_split[0]

    # Prefer explicit "DOI:" / "doi.org/" matches first
    explicit = re.findall(r"(?:doi\s*[:=]\s*|doi\.org/)(10\.\d{4,9}/[^\s\"'<>\]\)]+)", top_text + "\n" + page2_text[:1500], flags=re.IGNORECASE)
    for cand in explicit:
        nd = normalize_doi(cand)
        if nd:
            return nd

    for cand in DOI_EXTRACT_PATTERN.findall(top_text[:3500]):
        nd = normalize_doi(cand)
        if nd:
            return nd

    return None


def _extract_abstract(full_text: str) -> Optional[str]:
    m = re.search(
        r"(?:^|\n)\s*Abstract\s*[:.\-]?\s*\n?(.*?)(?=\n\s*(?:Keywords|Key\s+words|1\.?\s+Introduction|Introduction)\b)",
        full_text[:12000],
        flags=re.IGNORECASE | re.DOTALL,
    )
    if m:
        abs_text = _clean_text(m.group(1))
        if abs_text and len(abs_text) >= 40:
            return abs_text[:2500]
    return None


def _extract_dates_and_year(page1_text: str, doc_meta: Dict[str, Any]) -> Tuple[Optional[int], Optional[str]]:
    # Look for explicit publication year / date in first 3000 chars of page 1
    head = page1_text[:3000]
    full_date_match = re.search(
        r"(?:Published(?:\s+online)?|Publication\s+Date)\s*[:\-]?\s*(\d{1,2}\s+[A-Za-z]+\s+\d{4}|\d{4}-\d{2}-\d{2}|[A-Za-z]+\s+\d{1,2},?\s+\d{4})",
        head,
        flags=re.IGNORECASE,
    )
    pub_date_str = full_date_match.group(1).strip() if full_date_match else None
    parsed = parse_date_safe(pub_date_str)
    if parsed:
        pub_date_str = parsed.isoformat()

    year_candidates = re.findall(r"\b(19\d{2}|20[0-2]\d)\b", head)
    pub_year: Optional[int] = None
    current_yr = date.today().year + 1
    for yc in year_candidates:
        yi = int(yc)
        if 1990 <= yi <= current_yr:
            pub_year = yi
            break

    if pub_year is None and doc_meta.get("creationDate"):
        cm = re.search(r"D:(\d{4})", str(doc_meta["creationDate"]))
        if cm:
            yi = int(cm.group(1))
            if 1990 <= yi <= current_yr:
                pub_year = yi

    return pub_year, pub_date_str


def _extract_references_summary(full_text: str) -> Tuple[Optional[int], List[str]]:
    m = re.split(r"\n\s*(?:References|Bibliography|Literature\s+Cited)\s*\n", full_text, flags=re.IGNORECASE)
    if len(m) < 2:
        return None, []
    ref_section = m[-1]
    numbered = re.findall(r"(?:^|\n)\s*(?:\[\d+\]|\d{1,3}\.)\s+[A-Z]", ref_section)
    ref_dois = []
    for raw in DOI_EXTRACT_PATTERN.findall(ref_section):
        nd = normalize_doi(raw)
        if nd and nd not in ref_dois:
            ref_dois.append(nd)
    count = len(numbered) if numbered else (len(ref_dois) if ref_dois else None)
    return count, ref_dois[:50]


def _extract_authors_from_page1(page1_text: str, title: Optional[str], doc_meta: Dict[str, Any]) -> List[str]:
    meta_author = _clean_text(doc_meta.get("author"))
    if meta_author and len(meta_author) >= 3 and "unknown" not in meta_author.lower():
        parts = [p.strip() for p in re.split(r"[;,]\s*|\band\b", meta_author) if len(p.strip()) >= 3]
        if parts and len(parts) <= 30:
            return parts

    lines = [ln.strip() for ln in page1_text[:3000].splitlines() if ln.strip()]
    if title:
        # Look at lines right after title snippet
        title_frag = title[:28].lower()
        start_idx = 0
        for idx, ln in enumerate(lines):
            if title_frag in ln.lower():
                start_idx = idx + 1
                break
        cand_lines = lines[start_idx:start_idx + 5]
        for ln in cand_lines:
            if any(kw in ln.lower() for kw in ("abstract", "university", "department", "institute", "hospital", "email", "@", "correspondence")):
                break
            if "," in ln and len(ln) < 250:
                cleaned = re.sub(r"[\d\*†‡§]+", "", ln)
                parts = [p.strip() for p in re.split(r",|\band\b", cleaned) if len(p.strip()) >= 3]
                if 1 <= len(parts) <= 25:
                    return parts
    return []


def _score_title_match(query_title: str, cand: Dict[str, Any], year_hint: Optional[int]) -> float:
    c_title = (cand.get("title") or "").strip().lower()
    q_title = query_title.strip().lower()
    if not c_title or not q_title:
        return 0.0
    sim = difflib.SequenceMatcher(None, q_title, c_title).ratio()
    if year_hint and cand.get("publication_year"):
        if int(cand["publication_year"]) == int(year_hint):
            sim = min(1.0, sim + 0.04)
        elif abs(int(cand["publication_year"]) - int(year_hint)) > 3:
            sim = max(0.0, sim - 0.10)
    return round(sim, 4)


def extract_and_verify_pdf(filepath: str, original_filename: str, file_size_bytes: int) -> Dict[str, Any]:
    """
    Open a validated PDF securely, extract publication metadata, handle scanned PDFs via
    optional OCR, and verify/enrich via DOI lookup or title-based Crossref/OpenAlex matching.
    """
    doc = None
    try:
        try:
            # Read into memory: PyMuPDF keeps a damaged file locked on Windows, which would
            # stop the upload from being deleted.
            with open(filepath, "rb") as handle:
                doc = pymupdf.open(stream=handle.read(), filetype="pdf")
        except Exception as exc:
            raise DocumentProcessingError(
                "This PDF is damaged and could not be read. Try downloading it again.",
                code="corrupted_pdf",
                status_code=422,
            ) from exc

        if doc.is_encrypted or doc.needs_pass:
            raise DocumentProcessingError(
                "PDF is encrypted or password-protected. Please upload an unlocked PDF.",
                code="encrypted_pdf",
                status_code=422,
            )

        if doc.page_count == 0:
            raise DocumentProcessingError("PDF contains zero pages.", code="empty_pdf", status_code=422)

        page_texts: List[str] = []
        for idx in range(min(doc.page_count, 25)):
            page_texts.append(doc[idx].get_text("text") or "")

        page1_text = page_texts[0] if page_texts else ""
        page2_text = page_texts[1] if len(page_texts) > 1 else ""
        full_text = "\n".join(page_texts)

        ocr_used = False
        ocr_note = None
        if len(_clean_text(full_text[:3000]) or "") < 120:
            ocr_text, ocr_available, ocr_err = _attempt_ocr_on_pages(doc, max_pages=2)
            if ocr_text.strip():
                ocr_used = True
                page1_text = ocr_text
                full_text = ocr_text + "\n" + full_text
            else:
                ocr_note = ocr_err or "Document appears to be a scanned image PDF with minimal selectable text."

        doc_meta = doc.metadata or {}
        extracted_doi = _extract_doi_from_pdf(doc, page1_text, page2_text)
        extracted_title = _extract_title_from_page1_blocks(doc[0])
        if not extracted_title and _is_meaningful_pdf_title(doc_meta.get("title")):
            extracted_title = _clean_text(doc_meta.get("title"))

        extracted_authors = _extract_authors_from_page1(page1_text, extracted_title, doc_meta)
        extracted_abstract = _extract_abstract(full_text)
        extracted_year, extracted_date = _extract_dates_and_year(page1_text, doc_meta)
        ref_count, ref_dois = _extract_references_summary(full_text)
        page_count = doc.page_count
    finally:
        if doc is not None:
            try:
                doc.close()
            except Exception:
                pass

    extracted = {
        "doi": extracted_doi,
        "title": extracted_title,
        "authors": extracted_authors,
        "journal": None,
        "publisher": None,
        "abstract": extracted_abstract,
        "publication_year": extracted_year,
        "publication_date": extracted_date,
        "references_count": ref_count,
        "reference_dois_sample": ref_dois[:10],
        "page_count": page_count,
        "ocr_used": ocr_used,
        "ocr_note": ocr_note,
    }

    # Verify & enrich using DOI if found, else title matching via OpenAlex + Crossref
    match_status = "extracted_only"
    verified_metadata: Optional[Dict[str, Any]] = None
    candidate_matches: List[Dict[str, Any]] = []

    if extracted_doi:
        oa_w, oa_error = fetch_openalex_work(extracted_doi)
        cr_w, cr_error = fetch_crossref_work(extracted_doi)
        if oa_w or cr_w:
            record = build_publication_metadata(extracted_doi, oa_w, cr_w, get_retraction_watch_index())
            verified_metadata = {
                **{k: record[k] or extracted.get(k) for k in (
                    "doi", "title", "authors", "journal", "publisher", "publication_year", "publication_date")},
                "sources": [name for name in record["metadata_sources"] if name != "Retraction Watch"],
            }
            # The first DOI in a PDF can belong to a cited or related paper.
            similarity = _score_title_match(extracted_title or "", {"title": record["title"]}, None)
            matches = not extracted_title or similarity >= 0.45
            match_status = "doi_verified" if matches else "doi_title_mismatch"
        else:
            answered = all("not found" in (e or "").lower() for e in (oa_error, cr_error))
            match_status = "doi_unverified" if answered else "lookup_failed"
    elif extracted_title:
        oa_cands = search_openalex_by_title(extracted_title, year_hint=extracted_year, limit=5)
        cr_cands = search_crossref_by_title(
            extracted_title,
            author_hint=extracted_authors[0] if extracted_authors else None,
            limit=5,
        )
        merged_by_doi: Dict[str, Dict[str, Any]] = {}
        for c in (oa_cands or []) + (cr_cands or []):
            cd = c.get("doi")
            if not cd:
                continue
            sim = _score_title_match(extracted_title, c, extracted_year)
            c["similarity_score"] = sim
            if cd not in merged_by_doi or sim > merged_by_doi[cd]["similarity_score"]:
                merged_by_doi[cd] = c

        ranked = sorted(merged_by_doi.values(), key=lambda x: x["similarity_score"], reverse=True)
        plausible = [c for c in ranked if c["similarity_score"] >= 0.62][:5]
        candidate_matches = plausible

        if len(plausible) == 1 and plausible[0]["similarity_score"] >= 0.88:
            best = plausible[0]
            match_status = "title_matched_single"
            verified_metadata = {
                "doi": best["doi"],
                "title": best.get("title") or extracted_title,
                "authors": best.get("authors") or extracted_authors,
                "journal": best.get("journal"),
                "publisher": best.get("publisher"),
                "publication_year": best.get("publication_year") or extracted_year,
                "publication_date": best.get("publication_date") or extracted_date,
                "sources": [best.get("source", "OpenAlex")],
            }
        elif plausible:
            match_status = "ambiguous_matches"
        elif oa_cands is None or cr_cands is None:
            match_status = "lookup_failed"  # a source did not answer, so "no match" would be a guess
        else:
            match_status = "no_match_found"

    return {
        "file_info": {
            "filename": original_filename,
            "size_bytes": file_size_bytes,
            "size_mb": round(file_size_bytes / (1024.0 * 1024.0), 2),
            "page_count": page_count,
        },
        "extracted": extracted,
        "match_status": match_status,
        "verified_metadata": verified_metadata,
        "candidate_matches": candidate_matches,
        "requires_user_confirmation": match_status != "doi_verified",
    }
