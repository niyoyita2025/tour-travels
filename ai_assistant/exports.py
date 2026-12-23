"""
Download a saved report as an Excel workbook or a PDF. Both are made from the numbers saved with the report,
so a download always matches what the report page shows. Like the reports, they hold no customer names,
e-mail addresses or phone numbers.
"""

from io import BytesIO

from django.utils import timezone

FOREST = '123D32'
GOLD = 'F2B53A'


def _is_period_report(report):
    return bool((report.data or {}).get('period'))


def _change(row):
    return '' if row['change'] is None else f'{row["change"]:+d}%'


def filename(report, extension):
    data = report.data or {}
    stem = f'{data.get("period", "booking")}-report-{data.get("start", report.created_at.date().isoformat())}'
    return f'{stem}.{extension}'


# ---------- Excel ----------

def to_xlsx(report):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    head_font = Font(bold=True, color='FFFFFF')
    head_fill = PatternFill('solid', fgColor=FOREST)

    def table(sheet, header, rows, start_row):
        for col, title in enumerate(header, 1):
            cell = sheet.cell(row=start_row, column=col, value=title)
            cell.font, cell.fill = head_font, head_fill
        for r, row in enumerate(rows, start_row + 1):
            for col, value in enumerate(row, 1):
                sheet.cell(row=r, column=col, value=value)
        return start_row + len(rows) + 2

    def fit(sheet):
        for col in sheet.columns:
            width = max((len(str(c.value)) for c in col if c.value is not None), default=8)
            sheet.column_dimensions[get_column_letter(col[0].column)].width = min(max(width + 2, 10), 70)

    book = Workbook()
    summary = book.active
    summary.title = 'Summary'
    summary['A1'] = report.title
    summary['A1'].font = Font(bold=True, size=14, color=FOREST)
    summary['A2'] = f'Created {timezone.localtime(report.created_at):%d %b %Y %H:%M}'

    if not _is_period_report(report):
        for r, line in enumerate(report.body.splitlines(), 4):
            summary.cell(row=r, column=1, value=line)
        summary.column_dimensions['A'].width = 110
    else:
        data = report.data
        row = table(summary, ['Measure', data['label'], data['previous_label'], 'Change'],
                    [[c['label'], c['value'], c['previous'], _change(c)] for c in data['comparison']], 4)
        guide = data['guide']
        row = table(summary, ['Guide', 'Value'], [
            ['Visit times offered', guide['offered']], ['Visit times booked', guide['booked']],
            ['Times booked (%)', guide['usage']], ['Morning visits', guide['morning']],
            ['Afternoon visits', guide['afternoon']],
            ['Messages received', data['messages']['received']], ['Messages answered', data['messages']['answered']],
            ['New reviews', data['reviews']['count']], ['Average rating', data['reviews']['average'] or ''],
        ], row)
        summary.cell(row=row, column=1, value='Highlights').font = Font(bold=True, color=FOREST)
        for i, line in enumerate(data['highlights'], row + 1):
            summary.cell(row=i, column=1, value=line)
        row += len(data['highlights']) + 2
        summary.cell(row=row, column=1, value='Next steps').font = Font(bold=True, color=FOREST)
        for i, line in enumerate(data['actions'], row + 1):
            summary.cell(row=i, column=1, value=line)
        fit(summary)
        summary.column_dimensions['A'].width = 34

        visits = book.create_sheet('Visits')
        table(visits, ['Reference', 'Date', 'Start', 'Place', 'Extra places', 'Guests', 'Status'],
              [[v['reference'], v['date'], v['start'], v['place'], ', '.join(v['extras']), v['guests'], v['status_label']]
               for v in data['visits']], 1)
        fit(visits)

        places = book.create_sheet('Places')
        table(places, ['Place', 'Visits', 'Guests', 'Added as an extra place'],
              [[p['name'], p['visits'], p['guests'], p['as_extra']] for p in data['places']], 1)
        fit(places)

        if data['days']:
            days = book.create_sheet('Days')
            table(days, ['Date', 'Visits', 'Guests', 'Visit times offered', 'Visit times still free'],
                  [[d['label'], d['visits'], d['guests'], d['offered'], d['free']] for d in data['days']], 1)
            fit(days)

    for sheet in book.worksheets:
        for cells in sheet.iter_rows():
            for cell in cells:
                cell.alignment = Alignment(vertical='top', wrap_text=sheet.title == 'Summary' and cell.column == 1)
    out = BytesIO()
    book.save(out)
    return out.getvalue()


# ---------- PDF ----------

def to_pdf(report, site_name='Explore Rwanda'):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    forest = colors.HexColor('#' + FOREST)
    styles = getSampleStyleSheet()
    title = ParagraphStyle('t', parent=styles['Title'], textColor=forest, alignment=0, fontSize=18, spaceAfter=4)
    h2 = ParagraphStyle('h', parent=styles['Heading2'], textColor=forest, fontSize=13, spaceBefore=10, spaceAfter=6)
    body = ParagraphStyle('b', parent=styles['BodyText'], fontSize=9.5, leading=13)
    small = ParagraphStyle('s', parent=body, fontSize=8, textColor=colors.HexColor('#5b6b63'))

    def grid(header, rows, widths=None):
        cells = [[Paragraph(f'<b>{escape(str(h))}</b>', ParagraphStyle('th', parent=body, textColor=colors.white))
                  for h in header]]
        cells += [[Paragraph(escape(str(v)), body) for v in row] for row in rows]
        t = Table(cells, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), forest),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f3f7f4')]),
            ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#d5dfd9')),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ]))
        return t

    story = [Paragraph(escape(report.title), title),
             Paragraph(escape(f'{site_name} · created {timezone.localtime(report.created_at):%d %b %Y %H:%M}'), small), Spacer(1, 8)]
    if not _is_period_report(report):
        story += [Paragraph(escape(line) or '&nbsp;', body) for line in report.body.splitlines()]
    else:
        data = report.data
        story.append(Paragraph('Summary', h2))
        story += [Paragraph('• ' + escape(line), body) for line in data['highlights']]
        story.append(Paragraph('Next steps', h2))
        story += [Paragraph('• ' + escape(line), body) for line in data['actions']]
        story.append(Paragraph('Key numbers', h2))
        story.append(grid(['Measure', data['label'], data['previous_label'], 'Change'],
                          [[c['label'], c['value'], c['previous'], _change(c)] for c in data['comparison']],
                          [45 * mm, 45 * mm, 55 * mm, 25 * mm]))
        guide = data['guide']
        story.append(Spacer(1, 6))
        story.append(Paragraph(escape(f'Guide: {guide["booked"]} of {guide["offered"]} visit times booked ({guide["usage"]}%). '
                                      f'{guide["morning"]} morning and {guide["afternoon"]} afternoon visit(s).'), body))
        if data['places']:
            story.append(Paragraph('Places', h2))
            story.append(grid(['Place', 'Visits', 'Guests', 'Added as extra'],
                              [[p['name'], p['visits'], p['guests'], p['as_extra']] for p in data['places']],
                              [80 * mm, 25 * mm, 25 * mm, 40 * mm]))
        if data['days']:
            story.append(Paragraph('Day by day', h2))
            story.append(grid(['Date', 'Visits', 'Guests', 'Times offered', 'Times free'],
                              [[d['label'], d['visits'], d['guests'], d['offered'], d['free']] for d in data['days']]))
        if data['visits']:
            story.append(Paragraph('Visits', h2))
            story.append(grid(['Reference', 'Date', 'Start', 'Places', 'Guests', 'Status'],
                              [[v['reference'], v['day'], v['start'], ' → '.join([v['place']] + v['extras']),
                                v['guests'], v['status_label']] for v in data['visits']],
                              [24 * mm, 24 * mm, 15 * mm, 56 * mm, 17 * mm, 34 * mm]))
    story += [Spacer(1, 10), Paragraph('Made from the website\'s booking records. Totals and booking references only: '
                                       'no customer names or contact details.', small)]

    out = BytesIO()
    SimpleDocTemplate(out, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                      title=report.title).build(story)
    return out.getvalue()
