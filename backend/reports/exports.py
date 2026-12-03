import csv
import io
import unicodedata
from datetime import date, datetime
from decimal import Decimal
from xml.sax.saxutils import escape

from django.http import HttpResponse
from django.utils import timezone


def _cell_text(value):
    if value is None:
        return ''
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, 'f')
    return str(value)


def _spreadsheet_safe(value):
    value = _cell_text(value)
    if value.lstrip().startswith(('=', '+', '-', '@', '\t', '\r')):
        return "'" + value
    return value


def _private_response(content, content_type, filename):
    response = HttpResponse(content, content_type=content_type)
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    response['Cache-Control'] = 'private, no-store, max-age=0'
    response['Pragma'] = 'no-cache'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


def export_csv(report, filename, generated_at):
    output = io.StringIO(newline='')
    writer = csv.writer(output)
    writer.writerow([_spreadsheet_safe('Report'), _spreadsheet_safe(report.title)])
    writer.writerow([_spreadsheet_safe('Generated'), _spreadsheet_safe(generated_at.isoformat())])
    writer.writerow([_spreadsheet_safe('Filters'), _spreadsheet_safe(report.filter_description)])
    writer.writerow([])
    writer.writerow(['Summary'])
    for item in report.summary:
        writer.writerow([_spreadsheet_safe(item['label']), _spreadsheet_safe(item['value'])])
    writer.writerow([])
    writer.writerow([column.label for column in report.columns])
    for row in report.rows:
        writer.writerow([_spreadsheet_safe(row.get(column.key)) for column in report.columns])
    return _private_response('\ufeff' + output.getvalue(), 'text/csv; charset=utf-8', filename)


def export_xlsx(report, filename, generated_at):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    summary_sheet = workbook.active
    summary_sheet.title = 'Summary'
    summary_sheet.append([_spreadsheet_safe(report.title)])
    summary_sheet['A1'].font = Font(size=16, bold=True, color='0B6B52')
    summary_sheet.append([_spreadsheet_safe('Generated'), _spreadsheet_safe(generated_at.isoformat())])
    summary_sheet.append([_spreadsheet_safe('Filters'), _spreadsheet_safe(report.filter_description)])
    summary_sheet.append([])
    summary_sheet.append(['Summary metric', 'Value'])
    for cell in summary_sheet[5]:
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='0B6B52')
    for item in report.summary:
        summary_sheet.append([_spreadsheet_safe(item['label']), _spreadsheet_safe(item['value'])])
    summary_sheet.column_dimensions['A'].width = 30
    summary_sheet.column_dimensions['B'].width = 52
    summary_sheet.freeze_panes = 'A6'

    data_sheet = workbook.create_sheet('Data')
    data_sheet.append([column.label for column in report.columns])
    for cell in data_sheet[1]:
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='0B6B52')
        cell.alignment = Alignment(wrap_text=True)
    for row in report.rows:
        values = [_spreadsheet_safe(row.get(column.key)) for column in report.columns]
        data_sheet.append(values)
    data_sheet.freeze_panes = 'A2'
    data_sheet.auto_filter.ref = data_sheet.dimensions
    for index, column in enumerate(report.columns, start=1):
        width = min(max(len(column.label) + 3, 14), 36)
        data_sheet.column_dimensions[get_column_letter(index)].width = width
    for row in data_sheet.iter_rows(min_row=2):
        for cell in row:
            cell.number_format = '@'
            cell.alignment = Alignment(vertical='top', wrap_text=True)

    output = io.BytesIO()
    workbook.save(output)
    return _private_response(
        output.getvalue(),
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        filename,
    )


def export_pdf(report, filename, generated_at):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    def pdf_text(value):
        normalized = unicodedata.normalize('NFKD', _cell_text(value))
        return escape(normalized.encode('latin-1', 'replace').decode('latin-1'))

    output = io.BytesIO()
    page_size = landscape(A4)
    document = SimpleDocTemplate(
        output, pagesize=page_size, rightMargin=12 * mm, leftMargin=12 * mm,
        topMargin=12 * mm, bottomMargin=12 * mm, title=report.title,
    )
    styles = getSampleStyleSheet()
    title_style = styles['Title']
    title_style.textColor = colors.HexColor('#0b6b52')
    body_style = ParagraphStyle('ReportBody', parent=styles['BodyText'], fontName='Helvetica', fontSize=7, leading=9, alignment=TA_LEFT)
    head_style = ParagraphStyle('ReportHead', parent=body_style, fontName='Helvetica-Bold', textColor=colors.white, fontSize=7, leading=8)
    story = [Paragraph(pdf_text(report.title), title_style), Spacer(1, 3 * mm)]
    story.append(Paragraph(f'<b>Generated:</b> {pdf_text(generated_at.isoformat())}', body_style))
    story.append(Paragraph(f'<b>Filters:</b> {pdf_text(report.filter_description)}', body_style))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph('Summary', styles['Heading2']))
    summary_rows = [['Metric', 'Value']] + [[item['label'], item['value']] for item in report.summary]
    summary_table = Table(summary_rows, colWidths=[48 * mm, 94 * mm], hAlign='LEFT')
    summary_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0b6b52')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#d8e3df')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f4f8f6')]),
        ('LEFTPADDING', (0, 0), (-1, -1), 5), ('RIGHTPADDING', (0, 0), (-1, -1), 5),
    ]))
    story.extend([summary_table, Spacer(1, 5 * mm), Paragraph('Report data', styles['Heading2'])])

    header = [Paragraph(pdf_text(column.label), head_style) for column in report.columns]
    table_rows = [header]
    for row in report.rows:
        table_rows.append([Paragraph(pdf_text(row.get(column.key)), body_style) for column in report.columns])
    available_width = page_size[0] - document.leftMargin - document.rightMargin
    desired = [min(max(len(column.label) * 2.2 + 16, 34), 92) for column in report.columns]
    scale = available_width / sum(desired) if desired else 1
    widths = [max(24, width * scale) for width in desired]
    width_scale = available_width / sum(widths) if widths else 1
    widths = [width * width_scale for width in widths]
    data_table = LongTable(table_rows, colWidths=widths, repeatRows=1, hAlign='LEFT')
    data_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0b6b52')),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#d8e3df')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f4f8f6')]),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 3), ('RIGHTPADDING', (0, 0), (-1, -1), 3),
        ('TOPPADDING', (0, 0), (-1, -1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
    ]))
    story.append(data_table)
    document.build(story)
    return _private_response(output.getvalue(), 'application/pdf', filename)


EXPORTERS = {'csv': export_csv, 'xlsx': export_xlsx, 'pdf': export_pdf}
