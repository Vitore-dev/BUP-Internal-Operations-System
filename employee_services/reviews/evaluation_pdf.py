"""The Performance Evaluation as a PDF on BUP's letterhead, with the supervisor's electronic signature."""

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

NAVY = HexColor('#1B2A6B')
GREY = HexColor('#5A6385')
LINE = HexColor('#B9C1DE')
SHADE = HexColor('#EEF1FA')

CERTIFICATION = "I certify that this form was reviewed collaboratively and in full with the staff member evaluated above."
SIGNATURE_STATEMENT = "I understand that typing my name here is a legal representation of my signature."


def _when(value):
    if not value:
        return ''
    try:
        from django.utils import timezone
        value = timezone.localtime(value)
    except Exception:
        pass
    return value.strftime('%d %B %Y at %H:%M')


def generate_evaluation_pdf(evaluation):
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=14 * mm, bottomMargin=16 * mm,
                            title=f"Performance Evaluation - {evaluation.employee_name}")
    base = ParagraphStyle('base', fontName='Times-Roman', fontSize=10.5, leading=14)
    small = ParagraphStyle('small', parent=base, fontSize=9, leading=12, textColor=GREY)
    head = ParagraphStyle('head', parent=base, fontName='Times-Bold', fontSize=12.5, leading=16, textColor=NAVY,
                          spaceBefore=10, spaceAfter=4, keepWithNext=1)
    title = ParagraphStyle('title', parent=base, fontName='Times-Bold', fontSize=16, leading=20, textColor=NAVY,
                           alignment=TA_CENTER, spaceAfter=4)
    cell = ParagraphStyle('cell', parent=base, fontSize=10, leading=13)
    cellb = ParagraphStyle('cellb', parent=cell, fontName='Times-Bold')

    def P(text, style=base):
        text = escape((text or '').strip()) or '&nbsp;'
        return Paragraph(text.replace('\n', '<br/>'), style)

    def grid(rows, widths):
        t = Table(rows, colWidths=widths)
        t.setStyle(TableStyle([('GRID', (0, 0), (-1, -1), 0.5, LINE), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                               ('LEFTPADDING', (0, 0), (-1, -1), 5), ('RIGHTPADDING', (0, 0), (-1, -1), 5),
                               ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                               ('BACKGROUND', (0, 0), (0, -1), SHADE)]))
        return t

    e = evaluation
    full = 174 * mm
    story = []
    logo = os.path.join(settings.BASE_DIR, 'static', 'images', 'logo.png')
    if os.path.exists(logo):
        img = Image(logo, width=40 * mm, height=20 * mm)
        img.hAlign = 'LEFT'
        story.append(img)
    else:
        story.append(Paragraph('<b>BOTSWANA-UPENN PARTNERSHIP</b>', base))
    story.append(HRFlowable(width='100%', thickness=1.5, color=NAVY, spaceAfter=4 * mm, spaceBefore=2 * mm))
    story.append(Paragraph('BUP Performance Evaluation Form', title))
    sub = escape(e.round.name) + ('' if e.release_count <= 1 else f' (corrected copy, version {e.release_count})')
    story.append(Paragraph(sub, ParagraphStyle('sub', parent=small, alignment=TA_CENTER)))
    story.append(Paragraph('CONFIDENTIAL', ParagraphStyle('conf', parent=small, alignment=TA_CENTER, fontName='Times-Bold')))

    story.append(Paragraph('Employee and supervisor', head))
    story.append(grid([
        [P('Employee', cellb), P(e.employee_name, cell)],
        [P("Employee's job title", cellb), P(e.employee_job_title, cell)],
        [P('Supervisor', cellb), P(e.supervisor_name, cell)],
        [P("Supervisor's job title", cellb), P(e.supervisor_job_title, cell)],
        [P("Supervisor's department", cellb), P(e.supervisor_department, cell)],
        [P('Date of evaluation', cellb), P(e.evaluation_date.strftime('%d %B %Y') if e.evaluation_date else '', cell)],
    ], [55 * mm, full - 55 * mm]))

    story.append(Paragraph('Overall rating', head))
    story.append(Paragraph(f"<b>{e.overall_rating if e.overall_rating else '-'} out of 10</b>", base))
    story.append(Paragraph('Goals for the previous review period', head))
    story.append(P(e.get_previous_goals_display() if e.previous_goals else '—'))
    for label, value in (('Comments', e.comments), ('Goals for the upcoming review period', e.upcoming_goals),
                         ('Areas in which the employee excelled', e.excelled),
                         ('Areas in which the employee can improve', e.can_improve)):
        story.append(Paragraph(label, head))
        story.append(P(value or '—'))

    if e.signed_name:
        body = [Paragraph(f"<b>Signed electronically by {escape(e.signed_name)}</b> ({escape(e.supervisor_email)})", cell),
                P(_when(e.signed_at), small)]
    else:
        body = [P('Not yet signed', small)]
    sig = grid([[P('Supervisor signature', cellb), body]], [50 * mm, full - 50 * mm])
    story.append(KeepTogether([
        Paragraph('Certification and signature', head), Paragraph(escape(CERTIFICATION), base), Spacer(1, 1.5 * mm),
        Paragraph(escape(SIGNATURE_STATEMENT), base), Spacer(1, 2 * mm), sig, Spacer(1, 3 * mm),
        Paragraph(f"Evaluation reference {e.pk}. Signed electronically through the BUP operations system.", small)]))

    doc.build(story)
    buffer.seek(0)
    return buffer
