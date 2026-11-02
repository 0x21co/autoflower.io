"""PDF-Darstellung des Grow-Reports (Spec §41, §64, WP-036c).

§64 nennt „Grow Report PDF (später)" — die Spec selbst hat es vertagt; WP-036c holt es nach.

**Warum reportlab und kein optionales Nachinstallieren wie bei Parquet (WP-036b, ADR-0010):**
reine Python-Bibliothek, keine Systempakete (anders als WeasyPrint, das Pango/Cairo braucht —
auf einer ARM-Box in Raspberry-Pi-Klasse eine fragilere Installation). Gemessen 8,7 MB im
Image, gegen 197 MB bei pyarrow. Das ist klein genug für das Basis-Image.

**Ein PDF ist ein fester Stand, kein Live-Dokument** — dieselbe Haltung wie beim CSV-/
NDJSON-Export (WP-036a): der Report selbst wird bei jedem Aufruf neu gerechnet
(`analytics/report.py`), aber wer ihn als PDF herunterlädt, bekommt den Stand *dieses*
Downloads, erkennbar am Zeitstempel auf der Seite.

**Was hier absichtlich fehlt:** keine Grafik, kein Logo, kein Layout-Schnickschnack. Die
Zahlen und ihre Herkunft sind der Inhalt — ein Report, der hübscher aussieht als er belastbar
ist, wäre die falsche Reihenfolge.
"""

from __future__ import annotations

import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    ListFlowable,
    ListItem,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from analytics.report import GrowReport

_STYLES = getSampleStyleSheet()
_MUTED = colors.HexColor("#555555")
_WARN = colors.HexColor("#8a5a00")


def render_pdf(report: GrowReport, *, currency: str) -> bytes:
    """Baut das PDF aus einem bereits gerechneten `GrowReport`.

    Nimmt den fertigen Report entgegen statt ihn selbst zu bauen — dieselbe Trennung wie
    zwischen `analytics/report.build()` und `api/v1/grows.report_to_out()`: eine Funktion,
    die rechnet, eine andere, die darstellt. Sonst gäbe es eine dritte Stelle, die den
    Report kennt, und die würde als erste veralten.
    """
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=f"Grow #{report.number} — {report.name}",
    )

    muted = ParagraphStyle("Muted", parent=_STYLES["Normal"], textColor=_MUTED, fontSize=9)
    warn = ParagraphStyle("Warn", parent=_STYLES["Normal"], textColor=_WARN, fontSize=9)

    story: list[object] = [
        Paragraph(f"Grow #{report.number} — {report.name}", _STYLES["Title"]),
        Paragraph(
            f"Status {report.status} · gerechnet {report.computed_at:%Y-%m-%d %H:%M} UTC",
            muted,
        ),
        Spacer(1, 6 * mm),
    ]

    story.append(Paragraph("Kennzahlen (Spec §41)", _STYLES["Heading2"]))
    story.append(_key_facts_table(report, currency=currency))
    story.append(Spacer(1, 6 * mm))

    if report.averages:
        story.append(Paragraph("Durchschnittswerte", _STYLES["Heading2"]))
        story.append(_averages_table(report))
        story.append(Spacer(1, 6 * mm))

    if report.stability_by_phase:
        story.append(Paragraph("Klimastabilität je Phase", _STYLES["Heading2"]))
        story.append(_stability_table(report))
        story.append(Spacer(1, 6 * mm))

    story.append(Paragraph("Eingriffe", _STYLES["Heading2"]))
    story.append(
        Paragraph(
            f"Automation {report.interventions.automation} · AI {report.interventions.ai} · "
            f"Manuell {report.interventions.manual} · System {report.interventions.system} "
            f"· Gesamt {report.interventions.total}",
            _STYLES["Normal"],
        )
    )

    if report.missing:
        story.append(Spacer(1, 6 * mm))
        story.append(Paragraph("Was nicht gerechnet werden konnte", _STYLES["Heading2"]))
        story.append(
            ListFlowable(
                [ListItem(Paragraph(item, warn)) for item in report.missing],
                bulletType="bullet",
            )
        )

    doc.build(story)
    return buffer.getvalue()


def _key_facts_table(report: GrowReport, *, currency: str) -> Table:
    rows = [
        ["Dauer", f"{report.duration_days} Tage"],
        [
            "Energie",
            f"{report.energy.total_kwh:.1f} kWh"
            + ("" if report.energy_recorded else " (nicht erfasst)"),
        ],
        [
            "Wasser",
            f"{report.water_litres:.1f} l" if report.water_litres is not None else "nicht erfasst",
        ],
        [
            "Kosten",
            f"{report.grow_cost_total:.2f} {currency}"
            if report.grow_cost_total is not None
            else "nicht erfasst",
        ],
        [
            "Klimastabilität",
            f"{report.stability_percent:.0f} %"
            if report.stability_percent is not None
            else "nicht berechenbar",
        ],
    ]
    table = Table(rows, colWidths=[45 * mm, 100 * mm])
    table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LINEBELOW", (0, 0), (-1, -2), 0.3, colors.HexColor("#dddddd")),
            ]
        )
    )
    return table


def _averages_table(report: GrowReport) -> Table:
    rows = [["Größe", "Mittelwert", "Einheit", "Messwerte"]]
    for average in report.averages:
        rows.append([average.quantity, f"{average.value:.2f}", average.unit, str(average.samples)])
    table = Table(rows, colWidths=[45 * mm, 35 * mm, 30 * mm, 35 * mm])
    table.setStyle(_header_row_style())
    return table


def _stability_table(report: GrowReport) -> Table:
    rows = [["Phase", "Stabilität", "Messwerte", "Tage"]]
    for phase in report.stability_by_phase:
        rows.append(
            [phase.phase, f"{phase.percent:.0f} %", str(phase.samples), f"{phase.days:.1f}"]
        )
    table = Table(rows, colWidths=[45 * mm, 35 * mm, 35 * mm, 30 * mm])
    table.setStyle(_header_row_style())
    return table


def _header_row_style() -> TableStyle:
    return TableStyle(
        [
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.black),
            ("LINEBELOW", (0, 1), (-1, -1), 0.3, colors.HexColor("#dddddd")),
        ]
    )
