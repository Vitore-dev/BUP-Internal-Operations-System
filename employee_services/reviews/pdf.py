"""The signed review as a PDF: BUP's Mid-Year Review Evaluation Form, filled in, with the electronic signatures."""

import os
from io import BytesIO
from xml.sax.saxutils import escape

from django.conf import settings
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .constants import RATINGS, SIGNATURE_STATEMENT

NAVY = HexColor('#1B2A6B')
GOLD = HexColor('#C9A84C')
GREY = HexColor('#5A6385')
LINE = HexColor('#B9C1DE')
SHADE = HexColor('#EEF1FA')


def _when(value):
    if not value:
        return ''
    try:
        from django.utils import timezone
        value = timezone.localtime(value)
    except Exception:
        pass
    return value.strftime('%d %B %Y at %H:%M')


def generate_review_pdf(review):
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=14 * mm, bottomMargin=16 * mm,
                            title=f"{review.cycle.name} - {review.employee_name}")
    base = ParagraphStyle('base', fontName='Times-Roman', fontSize=10.5, leading=14)
    small = ParagraphStyle('small', parent=base, fontSize=9, leading=12, textColor=GREY)
    bold = ParagraphStyle('bold', parent=base, fontName='Times-Bold')
    head = ParagraphStyle('head', parent=base, fontName='Times-Bold', fontSize=12.5, leading=16, textColor=NAVY, spaceBefore=10, spaceAfter=4, keepWithNext=1)
    title = ParagraphStyle('title', parent=base, fontName='Times-Bold', fontSize=16, leading=20, textColor=NAVY, alignment=TA_CENTER, spaceAfter=4)
    cell = ParagraphStyle('cell', parent=base, fontSize=10, leading=13)
    cellb = ParagraphStyle('cellb', parent=cell, fontName='Times-Bold')

    def P(text, style=base):
        text = escape((text or '').strip()) or '&nbsp;'
        return Paragraph(text.replace('\n', '<br/>'), style)

    def grid(rows, widths, header=True):
        t = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
        style = [('GRID', (0, 0), (-1, -1), 0.5, LINE), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                 ('LEFTPADDING', (0, 0), (-1, -1), 5), ('RIGHTPADDING', (0, 0), (-1, -1), 5),
                 ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 4)]
        if header:
            style.append(('BACKGROUND', (0, 0), (-1, 0), SHADE))
        t.setStyle(TableStyle(style))
        return t

    story = []
    logo = os.path.join(settings.BASE_DIR, 'static', 'images', 'logo.png')
    if os.path.exists(logo):
        img = Image(logo, width=40 * mm, height=20 * mm)
        img.hAlign = 'LEFT'
        story.append(img)
    else:
        story.append(Paragraph('<b>BOTSWANA-UPENN PARTNERSHIP</b>', base))
    story.append(HRFlowable(width='100%', thickness=1.5, color=NAVY, spaceAfter=4 * mm, spaceBefore=2 * mm))

    kind = review.cycle.get_kind_display() if hasattr(review.cycle, 'get_kind_display') else review.cycle.name
    story.append(Paragraph(f"BUP {escape(kind)} Evaluation Form", title))
    story.append(Paragraph(escape(review.cycle.name), ParagraphStyle('sub', parent=small, alignment=TA_CENTER)))

    full = 174 * mm
    story.append(Paragraph('Employee Details', head))
    details = [
        [P('Employee Name', cellb), P(review.employee_name, cell)],
        [P('Department', cellb), P(review.department, cell)],
        [P('Job Title', cellb), P(review.job_title, cell)],
        [P('Date of Mid-Year Review', cellb), P(review.review_date.strftime('%d %B %Y') if review.review_date else '', cell)],
        [P("Supervisor's Name and Job Title", cellb), P(f"{review.supervisor_name}, {review.supervisor_job_title}".strip(', '), cell)],
    ]
    story.append(grid(details, [55 * mm, full - 55 * mm], header=False))

    story.append(Paragraph('Part I: completed by the employee before the meeting', head))
    rows = [[P('A. Objective', cellb), P('B. What progress has been made so far?', cellb)]]
    filled = [o for o in review.objectives.all() if (o.objective or '').strip() or (o.progress or '').strip()]
    for o in filled or [None]:
        rows.append([P(f"{o.position}. {o.objective}" if o else '', cell), P(o.progress if o else '', cell)])
    story.append(grid(rows, [full / 2, full / 2]))

    story.append(Paragraph('Part II: completed by the supervisor with the employee', head))
    story.append(Paragraph('<b>Competencies</b>', ParagraphStyle('lbl', parent=base, keepWithNext=1, spaceAfter=3)))
    rows = [[P('Competency', cellb), P("Has this competency been observed in the supervisee's performance thus far? Areas of improvement?", cellb)]]
    for c in review.competencies.all():
        rows.append([P(c.label, cell), P(c.comment, cell)])
    story.append(grid(rows, [45 * mm, full - 45 * mm]))

    story.append(Paragraph('Overall Progress Evaluation', head))
    for key, label, text in RATINGS:
        mark = '[X]' if review.overall_rating == key else '[&nbsp;&nbsp;]'
        story.append(Paragraph(f"<b>{mark}&nbsp;&nbsp;{escape(label)}</b>&nbsp;&nbsp;{escape(text)}", base))
        story.append(Spacer(1, 1.5 * mm))
    story.append(Paragraph('Performance Development Needs', head))
    story.append(P(review.development_needs or '\u2014'))
    story.append(Paragraph('General Comments', head))
    story.append(P(review.general_comments or '\u2014'))
    if (review.employee_comment or '').strip():
        story.append(Paragraph("Employee's Comment", head))
        story.append(P(review.employee_comment))

    signed = {s.role: s for s in review.signatures.all()}
    people = [('EMPLOYEE', 'Employee Signature', review.employee_name),
              ('SUPERVISOR', 'Supervisor Signature', review.supervisor_name),
              ('PI', 'PI Signature', review.pi_name)]
    sig_rows = []
    for role, label, fallback in people:
        s = signed.get(role)
        if s:
            # built directly, not through P(): this text is markup we wrote, with only the person's own words escaped
            body = [Paragraph(f"<b>Signed electronically by {escape(s.typed_name)}</b>" + (f" ({escape(s.email)})" if s.email else ''), cell),
                    P(_when(s.signed_at), small)]
        else:
            body = [P('Not yet signed' + (f" ({fallback})" if fallback else ''), small)]
        sig_rows.append([P(label, cellb), body])
    sig = grid(sig_rows, [50 * mm, full - 50 * mm], header=False)
    story.append(KeepTogether([Paragraph('Signatures', head), Paragraph(escape(SIGNATURE_STATEMENT), base), Spacer(1, 2 * mm), sig,
                               Spacer(1, 3 * mm),
                               Paragraph(f"Review reference {review.pk}. Signed electronically through the BUP operations system.", small)]))

    doc.build(story)
    buffer.seek(0)
    return buffer
