from io import BytesIO

from django.utils import timezone
from django.utils.html import escape
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


GREEN = colors.HexColor('#08785f')
DARK = colors.HexColor('#153f36')
MUTED = colors.HexColor('#64748b')
PALE = colors.HexColor('#eff8f5')
LINE = colors.HexColor('#dbe5e1')


def _payment_details(payment):
    if payment.donation_id:
        donation = payment.donation
        return {
            'title': 'Donation payment receipt',
            'payer': donation.donor_name or 'Donor',
            'purpose': donation.get_donation_type_display(),
            'designation': donation.allocated_to or 'General support',
        }

    if payment.sponsorship_id:
        sponsorship = payment.sponsorship
        child_name = sponsorship.child.full_name if sponsorship.child_id else 'Child sponsorship'
        return {
            'title': 'Sponsorship payment receipt',
            'payer': sponsorship.sponsor_name,
            'purpose': 'Monthly sponsorship installment',
            'designation': child_name,
        }

    contribution = payment.child_contribution
    sponsorship = contribution.sponsorship
    return {
        'title': 'Additional support payment receipt',
        'payer': sponsorship.sponsor_name,
        'purpose': contribution.title,
        'designation': sponsorship.child.full_name if sponsorship.child_id else 'Child support',
    }


def render_payment_receipt(payment):
    details = _payment_details(payment)
    issued_at = timezone.localtime(payment.paid_at or payment.created_at)
    receipt_id = f'KC-{payment.reference.hex.upper()}'
    reference = payment.tracker_token or str(payment.reference)

    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name='ReceiptBrand', parent=styles['Heading2'], fontName='Helvetica-Bold',
        fontSize=18, leading=22, textColor=GREEN, spaceAfter=0,
    ))
    styles.add(ParagraphStyle(
        name='ReceiptTitle', parent=styles['Heading2'], fontName='Helvetica-Bold',
        fontSize=13, leading=17, alignment=TA_RIGHT, textColor=DARK, spaceAfter=0,
    ))
    styles.add(ParagraphStyle(
        name='ReceiptSubtle', parent=styles['Normal'], fontSize=9, leading=13,
        textColor=MUTED,
    ))
    styles.add(ParagraphStyle(
        name='ReceiptLabel', parent=styles['Normal'], fontSize=8, leading=11,
        textColor=MUTED,
    ))
    styles.add(ParagraphStyle(
        name='ReceiptValue', parent=styles['Normal'], fontSize=10, leading=14,
        textColor=DARK,
    ))
    styles.add(ParagraphStyle(
        name='ReceiptAmount', parent=styles['Heading1'], fontName='Helvetica-Bold',
        fontSize=22, leading=27, textColor=GREEN, alignment=TA_RIGHT,
    ))

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=20 * mm,
        leftMargin=20 * mm,
        topMargin=19 * mm,
        bottomMargin=22 * mm,
        title=f'{details["title"]} {receipt_id}',
        author='KafalatCare',
    )

    def paragraph(value, style):
        return Paragraph(escape(str(value)), style)

    story = [
        Table(
            [[paragraph('KafalatCare', styles['ReceiptBrand']),
              paragraph('PAYMENT RECEIPT', styles['ReceiptTitle'])]],
            colWidths=[85 * mm, 85 * mm],
            style=TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('LINEBELOW', (0, 0), (-1, -1), 1.2, GREEN),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 12),
                ('LEFTPADDING', (0, 0), (-1, -1), 0),
                ('RIGHTPADDING', (0, 0), (-1, -1), 0),
            ]),
        ),
        Spacer(1, 10 * mm),
        paragraph(details['title'], styles['Heading1']),
        paragraph('Thank you for supporting children through KafalatCare.', styles['ReceiptSubtle']),
        Spacer(1, 8 * mm),
    ]

    amount_panel = Table(
        [[
            [paragraph('AMOUNT PAID', styles['ReceiptLabel']),
             paragraph('Verified payment', styles['ReceiptSubtle'])],
            paragraph(f'{payment.currency} {payment.amount:,.2f}', styles['ReceiptAmount']),
        ]],
        colWidths=[85 * mm, 85 * mm],
        style=TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), PALE),
            ('BOX', (0, 0), (-1, -1), 0.7, LINE),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 12),
            ('RIGHTPADDING', (0, 0), (-1, -1), 12),
            ('TOPPADDING', (0, 0), (-1, -1), 12),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 12),
        ]),
    )
    story.extend([amount_panel, Spacer(1, 8 * mm)])

    rows = [
        ('Receipt ID', receipt_id),
        ('Paid on', issued_at.strftime('%B %d, %Y at %I:%M %p')),
        ('Received from', details['payer']),
        ('Payment purpose', details['purpose']),
        ('Supporting', details['designation']),
        ('Payment method', 'Safepay'),
        ('Safepay reference', reference),
        ('Payment status', 'Paid'),
    ]
    table_data = []
    for label, value in rows:
        table_data.append([
            paragraph(label, styles['ReceiptLabel']),
            paragraph(value, styles['ReceiptValue']),
        ])
    details_table = Table(table_data, colWidths=[44 * mm, 126 * mm], hAlign='LEFT')
    details_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LINEBELOW', (0, 0), (-1, -1), 0.45, LINE),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#f8faf9')),
    ]))
    story.extend([details_table, Spacer(1, 11 * mm)])
    story.append(paragraph(
        'This document confirms a payment recorded by KafalatCare.',
        styles['ReceiptSubtle'],
    ))

    def draw_footer(canvas, _document):
        canvas.saveState()
        canvas.setStrokeColor(LINE)
        canvas.setLineWidth(0.6)
        canvas.line(20 * mm, 15 * mm, A4[0] - 20 * mm, 15 * mm)
        canvas.setFont('Helvetica', 8)
        canvas.setFillColor(MUTED)
        canvas.drawString(20 * mm, 10 * mm, 'KafalatCare | Payment confirmation')
        canvas.drawRightString(A4[0] - 20 * mm, 10 * mm, receipt_id)
        canvas.restoreState()

    document.build(story, onFirstPage=draw_footer, onLaterPages=draw_footer)
    return buffer.getvalue()
