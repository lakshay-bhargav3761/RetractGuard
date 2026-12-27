"""
RetractGuard PDF Report Generator
Generates genuine, downloadable PDF analysis reports using ReportLab containing
RetractGuard branding, publication metadata, analysis timestamp, risk score,
operating thresholds, SHAP explanations, feature values & sources, data completeness,
and scientific limitations. Never emits fake forensic or cryptographic claims.
"""

import io
from datetime import datetime, timezone
from typing import Dict, Any, List

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    HRFlowable,
)


def _safe_str(val: Any, fallback: str = "Unavailable") -> str:
    if val is None or val == "":
        return fallback
    return str(val)


def generate_analysis_pdf_report(analysis_result: Dict[str, Any]) -> bytes:
    """
    Compile a structured, honest academic risk analysis PDF report from a real
    inference payload and return raw PDF bytes.
    """
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        leftMargin=0.6 * inch,
        rightMargin=0.6 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
        title="RetractGuard Risk Analysis Report",
        author="RetractGuard Analytics Engine",
    )

    styles = getSampleStyleSheet()
    style_title = ParagraphStyle(
        "RGTitle",
        parent=styles["Heading1"],
        fontSize=17,
        leading=21,
        textColor=colors.HexColor("#1e293b"),
        spaceAfter=4,
    )
    style_sub = ParagraphStyle(
        "RGSub",
        parent=styles["Normal"],
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#475569"),
        spaceAfter=10,
    )
    style_h2 = ParagraphStyle(
        "RGH2",
        parent=styles["Heading2"],
        fontSize=12,
        leading=15,
        textColor=colors.HexColor("#312e81"),
        spaceBefore=10,
        spaceAfter=5,
    )
    style_body = ParagraphStyle(
        "RGBody",
        parent=styles["Normal"],
        fontSize=9,
        leading=13,
        textColor=colors.HexColor("#1e293b"),
    )
    style_cell = ParagraphStyle(
        "RGCell",
        parent=styles["Normal"],
        fontSize=8,
        leading=10.5,
        textColor=colors.HexColor("#1e293b"),
    )

    meta = analysis_result.get("paper_metadata", {})
    pred = analysis_result.get("prediction", {})
    comp = analysis_result.get("data_completeness", {})
    expl = analysis_result.get("explanations", {})
    signals = analysis_result.get("signals", {})

    story: List[Any] = []

    # 1. Branding Header
    story.append(Paragraph("RetractGuard — Research Paper Retraction Risk Report", style_title))
    ts = pred.get("prediction_timestamp") or datetime.now(timezone.utc).isoformat()
    story.append(
        Paragraph(
            f"Generated: {_safe_str(ts)} &nbsp;|&nbsp; Deployed Model: {_safe_str(pred.get('model_name'))} "
            f"(Schema v{_safe_str(pred.get('schema_version'))})",
            style_sub,
        )
    )
    story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#cbd5e1"), spaceAfter=10))

    # 2. Risk Assessment Summary
    score = pred.get("risk_score", 0.0)
    risk_level = _safe_str(pred.get("risk_level"))
    prob_pct = f"{score:.1f} / 100" if isinstance(score, (int, float)) else _safe_str(score)

    risk_color = "#dc2626" if risk_level == "High" else ("#d97706" if risk_level == "Moderate" else "#059669")
    summary_data = [
        [Paragraph("<b>Retraction Risk Score</b>", style_cell), Paragraph(f"<b><font color='{risk_color}'>{prob_pct}</font></b>", style_cell)],
        [Paragraph("<b>Risk Classification</b>", style_cell), Paragraph(f"<b><font color='{risk_color}'>{risk_level} Risk</font></b>", style_cell)],
        [Paragraph("<b>Calibration Basis</b>", style_cell), Paragraph(_safe_str(pred.get("calibration_note")), style_cell)],
        [Paragraph("<b>Operating Thresholds</b>", style_cell), Paragraph(_safe_str(pred.get("thresholds_note")), style_cell)],
        [
            Paragraph("<b>Data Completeness</b>", style_cell),
            Paragraph(
                f"{comp.get('available_count', 0)} / {comp.get('total_count', 0)} features available "
                f"({comp.get('completeness_pct', 0)}% — {_safe_str(comp.get('level'))})",
                style_cell,
            ),
        ],
    ]
    summary_table = Table(summary_data, colWidths=[1.8 * inch, 5.4 * inch])
    summary_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f8fafc")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(summary_table)
    story.append(Spacer(1, 6))
    story.append(
        Paragraph(
            "<b>Important Scientific Notice:</b> This score represents a statistical risk indicator estimated from "
            "bibliometric, citation-window, and metadata signals. It is <b>not</b> proof that a publication will be "
            "retracted or that any author has committed misconduct.",
            style_body,
        )
    )

    # 3. Publication Metadata
    story.append(Paragraph("1. Publication Metadata &amp; Source Status", style_h2))
    authors_disp = meta.get("authors_display") or (", ".join(meta.get("authors") or []) if meta.get("authors") else None)
    meta_rows = [
        ["Title", _safe_str(meta.get("title"))],
        ["DOI", _safe_str(meta.get("doi"))],
        ["Authors", _safe_str(authors_disp)],
        ["Journal", _safe_str(meta.get("journal"))],
        ["Publisher", _safe_str(meta.get("publisher"))],
        ["Publication Year / Date", f"{_safe_str(meta.get('publication_year'))} ({_safe_str(meta.get('publication_date'))})"],
        ["Open Access Status", _safe_str(meta.get("open_access_status"))],
        ["Metadata Sources", ", ".join(meta.get("metadata_sources") or []) or "Unavailable"],
        ["Retrieval Status", _safe_str(meta.get("retrieval_status"))],
    ]
    notice = meta.get("known_retraction_notice")
    if notice:
        meta_rows.append([
            "Retraction Watch Record",
            f"{_safe_str(notice.get('retraction_nature'))} on {_safe_str(notice.get('retraction_date'))} — {_safe_str(notice.get('reason'))}",
        ])
    meta_table = Table(
        [[Paragraph(f"<b>{k}</b>", style_cell), Paragraph(v, style_cell)] for k, v in meta_rows],
        colWidths=[1.8 * inch, 5.4 * inch],
    )
    meta_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f8fafc")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(meta_table)

    # 4. Key Factors Influencing the Prediction (SHAP)
    story.append(Paragraph(f"2. Key Factors Influencing the Prediction ({_safe_str(expl.get('method'))})", style_h2))
    factors = expl.get("factors") or []
    if factors:
        shap_rows = [[
            Paragraph("<b>Feature</b>", style_cell),
            Paragraph("<b>Value</b>", style_cell),
            Paragraph("<b>Status</b>", style_cell),
            Paragraph("<b>SHAP</b>", style_cell),
            Paragraph("<b>Association Summary</b>", style_cell),
        ]]
        for f in factors:
            contrib = f.get("contribution", 0.0)
            sign_str = f"{contrib:+.4f}" if isinstance(contrib, (int, float)) else str(contrib)
            shap_rows.append([
                Paragraph(_safe_str(f.get("label")), style_cell),
                Paragraph(_safe_str(f.get("formatted_value")), style_cell),
                Paragraph(_safe_str(f.get("availability_status")), style_cell),
                Paragraph(sign_str, style_cell),
                Paragraph(_safe_str(f.get("explanation")), style_cell),
            ])
        shap_table = Table(shap_rows, colWidths=[1.5 * inch, 0.9 * inch, 0.85 * inch, 0.75 * inch, 3.2 * inch])
        shap_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("PADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(shap_table)

    # 5. Extracted Signals & Sources
    story.append(Paragraph("3. Detailed Feature Signals &amp; Provenance", style_h2))
    obs_win = (signals.get("citation_network") or {}).get("observation_windows") or {}
    if obs_win.get("retrieval_date"):
        lw = obs_win.get("latest_window") or {}
        pw = obs_win.get("preceding_window") or {}
        story.append(
            Paragraph(
                f"<b>Citation Activity Observation Windows</b> (Retrieval Date: {obs_win['retrieval_date']}): "
                f"Latest 12 months [{_safe_str(lw.get('start'))} to {_safe_str(lw.get('end'))}] vs. "
                f"Preceding 12 months [{_safe_str(pw.get('start'))} to {_safe_str(pw.get('end'))}].",
                style_body,
            )
        )
        story.append(Spacer(1, 4))

    sig_rows = [[
        Paragraph("<b>Section</b>", style_cell),
        Paragraph("<b>Signal</b>", style_cell),
        Paragraph("<b>Value</b>", style_cell),
        Paragraph("<b>Status</b>", style_cell),
        Paragraph("<b>Source</b>", style_cell),
    ]]
    for sec_key, sec_title in (
        ("author_signals", "Author"),
        ("citation_network", "Citation"),
        ("journal_metadata", "Journal"),
    ):
        for item in (signals.get(sec_key) or {}).get("items", []):
            sig_rows.append([
                Paragraph(sec_title, style_cell),
                Paragraph(_safe_str(item.get("label")), style_cell),
                Paragraph(_safe_str(item.get("display_value")), style_cell),
                Paragraph(_safe_str(item.get("status")), style_cell),
                Paragraph(_safe_str(item.get("source")), style_cell),
            ])
    sig_table = Table(sig_rows, colWidths=[0.7 * inch, 1.8 * inch, 1.3 * inch, 0.9 * inch, 2.5 * inch])
    sig_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("PADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(sig_table)

    # 6. Scientific Limitations
    story.append(Paragraph("4. Methodology &amp; Scientific Limitations", style_h2))
    story.append(
        Paragraph(
            "1) Predictions reflect statistical correlations learned from a matched sample of Retraction Watch records "
            "and non-retracted OpenAlex publications, not universal population prevalence. "
            "2) Missing fields (such as peer-review turnaround when publishers do not deposit received/accepted dates in "
            "Crossref, or historical co-author graphs for unresolved author IDs) are median-imputed by the trained pipeline "
            "and explicitly marked as Unavailable above, reducing prediction certainty. "
            "3) Feature attributions (SHAP values) describe model sensitivity, not causal proof.",
            style_body,
        )
    )

    doc.build(story)
    buffer.seek(0)
    return buffer.read()
