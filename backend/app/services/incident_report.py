"""One-click PDF report of an incident."""

import io
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

BRAND = colors.HexColor("#465FFF")


@dataclass
class AlertRow:
    type: str
    message: str
    triggered_at: datetime
    review: str
    ended_at: datetime | None = None
    detections: int = 1


@dataclass
class ReportData:
    incident_id: int
    title: str
    description: str | None
    camera: str
    priority: str
    status: str
    created_at: datetime
    acknowledged: str
    resolved: str
    generated_by: str
    generated_at: datetime
    alerts: list[AlertRow] = field(default_factory=list)
    photos: list[Path] = field(default_factory=list)
    has_video: bool = False


def when(value: datetime | None) -> str:
    return value.astimezone().strftime("%d %b %Y, %H:%M:%S") if value else "-"


def _message(a: AlertRow) -> str:
    if a.ended_at is None:
        return a.message
    seconds = round((a.ended_at - a.triggered_at).total_seconds())
    lasted = f"{seconds // 60} min {seconds % 60} s" if seconds >= 60 else f"{seconds} s"
    return f"{a.message} (lasted {lasted}, {a.detections} detection{'s' if a.detections != 1 else ''})"


def build(data: ReportData) -> bytes:
    styles = getSampleStyleSheet()
    body, heading = styles["BodyText"], styles["Heading3"]

    # Titles and messages are user text: escape them, Paragraph parses markup.
    def cell(text: str) -> Paragraph:
        return Paragraph(escape(text), body)

    def table(rows: list[list], widths: list[float], header: bool) -> Table:
        t = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
        style = [("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey), ("VALIGN", (0, 0), (-1, -1), "TOP")]
        area = ((0, 0), (-1, 0)) if header else ((0, 0), (0, -1))
        style.append(("BACKGROUND", *area, colors.whitesmoke))
        t.setStyle(TableStyle(style))
        return t

    story: list = [
        Paragraph(f'<font color="{BRAND.hexval().replace("0x", "#")}"><b>UniVerse</b></font> Incident report', body),
        Paragraph(escape(f"Incident #{data.incident_id}: {data.title}"), styles["Title"]),
        table(
            [
                [cell(k), cell(v)]
                for k, v in (
                    ("Camera", data.camera),
                    ("Priority", data.priority),
                    ("Status", data.status),
                    ("Created", when(data.created_at)),
                    ("Acknowledged", data.acknowledged),
                    ("Resolved", data.resolved),
                    ("Description", data.description or "-"),
                )
            ],
            [38 * mm, 132 * mm],
            header=False,
        ),
        Spacer(1, 6 * mm),
        Paragraph("Alerts", heading),
    ]
    if data.alerts:
        rows = [[cell(h) for h in ("Time", "Type", "Message", "Review")]]
        rows += [[cell(when(a.triggered_at)), cell(a.type), cell(_message(a)), cell(a.review)] for a in data.alerts]
        story.append(table(rows, [42 * mm, 38 * mm, 62 * mm, 28 * mm], header=True))
    else:
        story.append(Paragraph("This incident was not created from an alert.", body))

    story += [Spacer(1, 6 * mm), Paragraph("Evidence", heading)]
    for photo in data.photos:
        image = Image(str(photo))
        scale = min(150 * mm / image.imageWidth, 90 * mm / image.imageHeight)
        image.drawWidth, image.drawHeight = image.imageWidth * scale, image.imageHeight * scale
        story += [image, Spacer(1, 3 * mm)]
    if not data.photos:
        story.append(Paragraph("No evidence is stored for this incident.", body))
    elif data.has_video:
        story.append(Paragraph("The full evidence video is on the Incidents page of the dashboard.", body))
    story += [
        Spacer(1, 6 * mm),
        Paragraph(escape(f"Generated {when(data.generated_at)} by {data.generated_by}."), styles["Italic"]),
    ]

    out = io.BytesIO()
    SimpleDocTemplate(
        out, pagesize=A4, title=f"Incident {data.incident_id}", leftMargin=20 * mm, rightMargin=20 * mm
    ).build(story)
    return out.getvalue()
