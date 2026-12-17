"""Word (.docx, the editable copy) and PDF (the shareable copy) of a breakdown,
both built from the same data (aftercall.sections()).

A file the app wrote earlier is never overwritten if someone edited it by hand: the
app keeps a hash of every file it writes, re-checks it before writing again, and saves
the new file beside the edited one instead.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from . import aftercall


def _safe(s: str) -> str:
    return re.sub(r"[^\w\- .]+", "", s or "").strip()[:60] or "call"


def base_name(d: dict, vid: str) -> str:
    return f"Breakdown - {_safe(d.get('rep'))} - {_safe(d.get('date'))} - {_safe(d.get('title') or d.get('call'))} - {vid}"


def _hash(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _ledger(folder: Path) -> tuple[Path, dict]:
    p = folder / ".written.json"
    try:
        return p, json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return p, {}


def _target(folder: Path, name: str, ledger: dict) -> Path:
    """The path to write: the same file if it's unchanged since we wrote it, else a new one beside it."""
    p = folder / name
    if not p.exists() or ledger.get(name) == _hash(p):
        return p
    stem, ext = p.stem, p.suffix
    n = 2
    while (folder / f"{stem} ({n}){ext}").exists():
        n += 1
    return folder / f"{stem} ({n}){ext}"


def write_docx(d: dict, path: Path) -> None:
    from docx import Document
    from docx.shared import Pt

    doc = Document()
    doc.styles["Normal"].font.size = Pt(10)
    doc.add_heading(f"Call breakdown: {d.get('title') or d.get('call')}", level=1)
    doc.add_paragraph(f"{d.get('rep', '')} · {d.get('date', '')} · {d.get('length', '')}")
    for sec in aftercall.sections(d):
        doc.add_heading(sec["title"], level=2)
        if "text" in sec:
            doc.add_paragraph(sec["text"] + (f" ({sec['cites']})" if sec.get("cites") else ""))
            continue
        if not sec["rows"]:
            doc.add_paragraph("None.")
            continue
        t = doc.add_table(rows=1, cols=len(sec["head"]))
        t.style = "Table Grid"
        for i, h in enumerate(sec["head"]):
            t.rows[0].cells[i].text = h
            for r in t.rows[0].cells[i].paragraphs[0].runs:
                r.bold = True
        for row in sec["rows"]:
            cells = t.add_row().cells
            for i, v in enumerate(row):
                cells[i].text = str(v)
    doc.add_paragraph().add_run("Times are call time (mm:ss) and match the transcript.").italic = True
    doc.save(str(path))


def write_pdf(d: dict, path: Path) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    ss = getSampleStyleSheet()
    small = ss["BodyText"].clone("small", fontSize=8.5, leading=10.5)
    story = [Paragraph(escape(f"Call breakdown: {d.get('title') or d.get('call')}"), ss["Title"]),
             Paragraph(escape(f"{d.get('rep', '')} · {d.get('date', '')} · {d.get('length', '')}"), ss["BodyText"]),
             Spacer(1, 8)]
    width = letter[0] - 1.2 * inch
    for sec in aftercall.sections(d):
        story.append(Paragraph(escape(sec["title"]), ss["Heading2"]))
        if "text" in sec:
            story.append(Paragraph(escape(sec["text"] + (f" ({sec['cites']})" if sec.get("cites") else "")), ss["BodyText"]))
            continue
        if not sec["rows"]:
            story.append(Paragraph("None.", ss["BodyText"]))
            continue
        data = [[Paragraph("<b>%s</b>" % escape(h), small) for h in sec["head"]]]
        data += [[Paragraph(escape(str(c)), small) for c in row] for row in sec["rows"]]
        n = len(sec["head"])
        weights = {5: [0.12, 0.13, 0.35, 0.3, 0.1], 4: [0.1, 0.15, 0.4, 0.35], 2: [0.25, 0.75],
                   6: [0.05, 0.1, 0.4, 0.12, 0.18, 0.15]}.get(n, [1 / n] * n)
        t = Table(data, colWidths=[w * width for w in weights], repeatRows=1)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef1f7")),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(t)
    story.append(Spacer(1, 6))
    story.append(Paragraph("<i>Times are call time (mm:ss) and match the transcript.</i>", small))
    SimpleDocTemplate(str(path), pagesize=letter, leftMargin=0.6 * inch, rightMargin=0.6 * inch,
                      topMargin=0.6 * inch, bottomMargin=0.6 * inch,
                      title="Call breakdown").build(story)


def write_outputs(d: dict, folder: Path, vid: str) -> dict:
    """Write the .docx and .pdf for this version. Returns {"docx": path, "pdf": path}."""
    folder.mkdir(parents=True, exist_ok=True)
    ledger_path, ledger = _ledger(folder)
    name = base_name(d, vid)
    out = {}
    for ext, fn in (("docx", write_docx), ("pdf", write_pdf)):
        p = _target(folder, f"{name}.{ext}", ledger)
        fn(d, p)
        ledger[p.name] = _hash(p)
        out[ext] = str(p)
    ledger_path.write_text(json.dumps(ledger, indent=2), encoding="utf-8")
    return out
