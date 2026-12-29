"""PDF analysis report (ReportLab)."""

import io
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Flowable, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INK, SOFT, LINE = colors.HexColor("#1f2933"), colors.HexColor("#5f6b76"), colors.HexColor("#d7dce1")
ACCENT = colors.HexColor("#2f5d8a")
UP, DOWN = colors.HexColor("#b5654a"), colors.HexColor("#4c7d74")
TONES = {"Low": DOWN, "Moderate": colors.HexColor("#a67c2e"), "High": UP}
WIDTH = A4[0] - 40 * mm - 12  # the page frame pads 6 points on each side

BODY = ParagraphStyle("body", fontName="Helvetica", fontSize=9.2, leading=13, textColor=INK)
SMALL = ParagraphStyle("small", parent=BODY, fontSize=8, leading=11, textColor=SOFT)
HEAD = ParagraphStyle("head", parent=BODY, fontName="Helvetica-Bold", fontSize=11.5, leading=15, spaceBefore=13, spaceAfter=5)
TITLE = ParagraphStyle("title", parent=BODY, fontName="Helvetica-Bold", fontSize=14.5, leading=19)
BRAND = ParagraphStyle("brand", parent=BODY, fontName="Helvetica-Bold", fontSize=10.5, textColor=ACCENT)

# The built-in PDF fonts cover Latin-1; map common typographic characters that are not.
_REPLACE = str.maketrans({"\u2010": "-", "\u2011": "-", "\u2212": "-", "\u2009": " ", "\u202f": " ", "\u2002": " "})


def _text(value: Any, fallback: str = "Unavailable") -> str:
    """Escape untrusted text for ReportLab's markup parser."""
    if value is None or value == "" or value == []:
        return fallback
    return escape(str(value).translate(_REPLACE))


def _percent(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{100 * value:.0f}%"


class ScoreBar(Flowable):
    """0-100 scale with category boundaries and a marker at the score."""

    def __init__(self, score: float, limits: Dict[str, float], colour: colors.Color):
        super().__init__()
        self.score, self.limits, self.colour = score, limits, colour
        self.width, self.height = WIDTH, 13 * mm

    def draw(self) -> None:
        c, y = self.canv, 6 * mm
        c.setFillColor(colors.HexColor("#edf0f2"))
        c.roundRect(0, y, self.width, 2.4 * mm, 1.2 * mm, stroke=0, fill=1)
        c.setFillColor(self.colour)
        c.roundRect(0, y, max(2.4 * mm, self.width * self.score / 100), 2.4 * mm, 1.2 * mm, stroke=0, fill=1)
        edges = [0, self.limits["moderate_min"], self.limits["high_min"], 100]
        c.setFont("Helvetica", 7.5)
        for i, name in enumerate(("Low", "Moderate", "High")):
            c.setFillColor(SOFT)
            c.drawCentredString(self.width * (edges[i] + edges[i + 1]) / 200, 1.5 * mm, name)
            if i:
                c.setStrokeColor(colors.white)
                c.setLineWidth(1.4)
                c.line(self.width * edges[i] / 100, y, self.width * edges[i] / 100, y + 2.4 * mm)


class ContributionBar(Flowable):
    """Signed bar around a centre line."""

    def __init__(self, value: float, largest: float, width: float = 38 * mm):
        super().__init__()
        self.value, self.largest, self.width, self.height = value, largest or 1.0, width, 3 * mm

    def draw(self) -> None:
        c, mid = self.canv, self.width / 2
        length = mid * min(1.0, abs(self.value) / self.largest)
        c.setFillColor(UP if self.value > 0 else DOWN)
        c.rect(mid if self.value > 0 else mid - length, 0, length, self.height, stroke=0, fill=1)
        c.setStrokeColor(LINE)
        c.line(mid, -1, mid, self.height + 1)


def _table(rows: List[List[Any]], widths: List[float], header: bool = False) -> Table:
    table = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    style = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (0, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5), ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
    ]
    table.setStyle(TableStyle(style))
    return table


def _facts(pairs: List[tuple]) -> Table:
    return _table([[Paragraph(k, SMALL), Paragraph(v, BODY)] for k, v in pairs], [38 * mm, WIDTH - 38 * mm])


def _signals(section: Dict[str, Any]) -> Table:
    rows = [[Paragraph(h, SMALL) for h in ("Signal", "Value", "Measured at", "Source")]]
    for item in section.get("items") or []:
        value = _text(item.get("display_value"))
        rows.append([
            Paragraph(_text(item.get("label")), BODY),
            Paragraph(f'<font color="#5f6b76">{value}</font>' if item.get("status") == "unavailable" else value, BODY),
            Paragraph(_text(item.get("measured_at"), "-"), SMALL),
            Paragraph(_text(item.get("note") or item.get("source"), "-"), SMALL),
        ])
    return _table(rows, [54 * mm, 28 * mm, 34 * mm, WIDTH - 116 * mm], header=True)


def _footer(canvas: Any, doc: Any) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(SOFT)
    canvas.drawString(20 * mm, 11 * mm, "RetractGuard. Statistical indicator only, not evidence of misconduct.")
    canvas.drawRightString(A4[0] - 20 * mm, 11 * mm, f"Page {doc.page}")
    canvas.restoreState()


def generate_analysis_pdf_report(analysis_result: Dict[str, Any]) -> bytes:
    """Render an analysis payload to PDF bytes. Missing sections degrade to 'Unavailable'."""
    meta, pred = analysis_result.get("paper_metadata") or {}, analysis_result.get("prediction") or {}
    completeness, shap = analysis_result.get("data_completeness") or {}, analysis_result.get("explanations") or {}
    signals, observation = analysis_result.get("signals") or {}, analysis_result.get("observation") or {}
    context, evidence = pred.get("evaluation_context") or {}, pred.get("category_evidence") or {}
    generated = datetime.now(timezone.utc).strftime("%d %B %Y, %H:%M UTC")
    level = _text(pred.get("risk_level"))
    score = float(pred.get("risk_score") or 0.0)
    limits = {"moderate_min": 30.0, "high_min": 60.0, **(pred.get("operating_thresholds") or {})}

    story: List[Any] = [
        Paragraph("RetractGuard", BRAND),
        Paragraph(f"Retraction risk analysis. Generated {generated}.", SMALL),
        Spacer(1, 7 * mm),
        Paragraph(_text(meta.get("title"), "Untitled document"), TITLE),
        Spacer(1, 2 * mm),
    ]
    notice = meta.get("known_retraction_notice")
    if notice:
        story.append(Paragraph(
            f"<b>Retraction Watch lists this paper.</b> {_text(notice.get('retraction_nature'), 'Notice')}, "
            f"{_text(notice.get('retraction_date'), 'date unknown')}. This record is separate from the score below.", BODY))
        story.append(Spacer(1, 2 * mm))
    story.append(_facts([
        ("Authors", _text(meta.get("authors_display") or ", ".join(meta.get("authors") or []))),
        ("Journal", _text(meta.get("journal"))), ("Publisher", _text(meta.get("publisher"))),
        ("Published", _text(meta.get("publication_date") or meta.get("publication_year"))),
        ("DOI", _text(meta.get("doi"))), ("Metadata sources", _text(", ".join(meta.get("metadata_sources") or []))),
    ]))

    colour = TONES.get(level, SOFT)
    risk: List[Any] = [
        Paragraph("Retraction Risk Indicator", HEAD),
        Paragraph(f'<font size="21" color="{colour.hexval().replace("0x", "#")}"><b>{score:.1f}</b></font> '
                  f'<font color="#5f6b76">out of 100</font> &nbsp; <b>{level}</b>',
                  ParagraphStyle("score", parent=BODY, leading=27)),
        ScoreBar(score, limits, colour), Spacer(1, 2 * mm),
        Paragraph(_text(pred.get("disclaimer"), "This is not proof of misconduct or a prediction guarantee."), BODY),
        Spacer(1, 2 * mm),
    ]
    facts = [
        ("Data completeness", f"{completeness.get('available_count', 0)} of {completeness.get('total_count', 0)} signals available. "
                              "This describes the inputs, not how certain the model is."),
        ("Observation date", f"{_text(observation.get('observation_date'))}. {_text(observation.get('note'), '')}"),
    ]
    if evidence.get("papers"):
        ci = evidence.get("ci") or [None, None]
        facts.append(("Papers in this category", (
            f"{evidence['retracted']} of {evidence['papers']} test papers scored {level} were retracted "
            f"({_percent(evidence.get('observed_rate'))}, 95% interval {_percent(ci[0])} to {_percent(ci[1])}). "
            "The study oversamples retractions, so real-world rates are far lower.")))
    story += [KeepTogether(risk), _facts(facts)]

    factors = shap.get("factors") or []
    if factors:
        # Probability units read better as points on the 0-100 scale, as in the interface.
        scale, unit, digits = (100, "points before calibration", 1) if shap.get("unit") == "probability" else (1, _text(shap.get("unit"), "model units"), 3)
        largest = max(abs(float(f.get("contribution") or 0)) for f in factors)
        rows = [[Paragraph(h, SMALL) for h in ("Signal", "Value", "Lowered / raised", "Contribution")]]
        for f in factors:
            value = float(f.get("contribution") or 0)
            rows.append([Paragraph(_text(f.get("label")), BODY), Paragraph(_text(f.get("formatted_value")), BODY),
                         ContributionBar(value, largest), Paragraph(f"{scale * value:+.{digits}f}", BODY)])
        story += [KeepTogether([
            Paragraph("What influenced this assessment", HEAD), Paragraph(_text(shap.get("summary"), ""), BODY), Spacer(1, 1.5 * mm),
            _table(rows, [62 * mm, 32 * mm, 44 * mm, WIDTH - 138 * mm], header=True), Spacer(1, 1.5 * mm),
            Paragraph(f"{_text(shap.get('method'))}, in {unit}. {_text(shap.get('caveat'), '')}", SMALL),
        ])]

    for key, name in (("author_signals", "Author Signals"), ("citation_network", "Citation Network"),
                      ("journal_metadata", "Journal & Publication Metadata")):
        section = signals.get(key) or {}
        if section.get("items"):
            story.append(KeepTogether([Paragraph(_text(name), HEAD), _signals(section)]))

    model = [("Model", f"{_text(pred.get('model_name'))}, schema {_text(pred.get('schema_version'))}"),
             ("Calibration", _text(pred.get("calibration_note")))]
    if context:
        roc, pr = context.get("roc_auc_ci") or ["?", "?"], context.get("pr_auc_ci") or ["?", "?"]
        model.append(("Evaluated on", _text(context.get("evaluated_on"))))
        model.append(("Test performance", (
            f"ROC-AUC {context.get('roc_auc')} (95% interval {roc[0]} to {roc[1]}). PR-AUC {context.get('pr_auc')} "
            f"({pr[0]} to {pr[1]}), where random guessing would score {context.get('prevalence')}.")))
    story.append(KeepTogether([Paragraph("Model and evaluation", HEAD), _facts(model)]))

    limitations = (
        "The model learned from papers published between 2012 and 2017, scored 24 months after publication, and predicts "
        "retraction in the following 36 months. It is less reliable outside that setting.",
        "It sees metadata only. It does not read the paper, check its data or images, or judge its conclusions.",
        "Unavailable signals are filled with typical values, which makes a score less specific to the paper.",
        "Retraction also reflects how closely a paper was scrutinised. A low score does not certify a paper.",
        "Do not use this report as the basis for an accusation, or for decisions about hiring, funding or publication.",
    )
    story.append(KeepTogether([Paragraph("Limitations and responsible use", HEAD)]
                              + [Paragraph(f"- {item}", ParagraphStyle("li", parent=BODY, leftIndent=9, firstLineIndent=-7, spaceAfter=2)) for item in limitations]))

    buffer = io.BytesIO()
    SimpleDocTemplate(
        buffer, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=17 * mm, bottomMargin=19 * mm,
        title="RetractGuard retraction risk analysis", author="RetractGuard",
    ).build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buffer.getvalue()
