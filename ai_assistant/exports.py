"""
Download a saved report as a PDF document or an Excel workbook, laid out like a company report:

* PDF   - a header band and page numbers on every page, a cover block with the period and a QR code that opens
          the report online, then numbered sections: summary, key figures, the guide's time, places, day by
          day, the visit log with totals, messages and reviews, recommendations, and a sign-off.
* Excel - one sheet per section with a title block, frozen headings, number columns aligned right and totals.

Both are made from the numbers saved with the report, so a download always matches the report page. They list
booking references only: no customer names, e-mail addresses or phone numbers.
"""

from io import BytesIO

from django.utils import timezone

FOREST = '123D32'
GREEN = '1F8A5B'
GOLD = 'F2B53A'
SOFT = 'F3F7F4'
LINE = 'D5DFD9'
MUTED = '5B6B63'


def _is_period_report(report):
    return bool((report.data or {}).get('period'))


def _change(row):
    return '–' if row['change'] is None else f'{row["change"]:+d}%'


def filename(report, extension):
    data = report.data or {}
    stem = f'{data.get("period", "booking")}-report-{data.get("start", report.created_at.date().isoformat())}'
    return f'{stem}.{extension}'


def _created(report):
    return timezone.localtime(report.created_at).strftime('%d %b %Y, %H:%M')


def _author(report):
    user = report.created_by
    return (user.get_full_name() or user.username) if user else 'an administrator'


# ---------- QR code ----------

def qr_drawing(url, size=90):
    """A QR code that opens `url`, as a reportlab Drawing `size` points square."""
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing

    widget = QrCodeWidget(url, barLevel='M')
    x1, y1, x2, y2 = widget.getBounds()
    drawing = Drawing(size, size, transform=[size / (x2 - x1), 0, 0, size / (y2 - y1), 0, 0])
    drawing.add(widget)
    return drawing


def qr_svg(url, size=120):
    """The same QR code as an SVG image for the report page."""
    from reportlab.graphics import renderSVG

    svg = renderSVG.drawToString(qr_drawing(url, size))
    return svg[svg.index('<svg'):]  # without the XML declaration, so it can sit inside the page


# ---------- Excel ----------

def to_xlsx(report, url=''):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    thin = Side(style='thin', color=LINE)
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    head_font, head_fill = Font(bold=True, color='FFFFFF'), PatternFill('solid', fgColor=FOREST)
    zebra = PatternFill('solid', fgColor=SOFT)
    total_fill = PatternFill('solid', fgColor='E3EFE8')

    def title_block(sheet, heading, columns):
        sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=columns)
        sheet['A1'] = report.title
        sheet['A1'].font = Font(bold=True, size=15, color=FOREST)
        sheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=columns)
        sheet['A2'] = f'{heading} · created {_created(report)} by {_author(report)}'
        sheet['A2'].font = Font(italic=True, color=MUTED)
        if url:
            sheet.merge_cells(start_row=3, start_column=1, end_row=3, end_column=columns)
            sheet['A3'] = 'Open this report online'
            sheet['A3'].hyperlink = url
            sheet['A3'].font = Font(color=GREEN, underline='single')
        return 5

    def table(sheet, header, rows, start, totals=None, numeric_from=1, widths=None):
        for col, title in enumerate(header, 1):
            cell = sheet.cell(row=start, column=col, value=title)
            cell.font, cell.fill, cell.border = head_font, head_fill, box
            cell.alignment = Alignment(horizontal='right' if col > numeric_from else 'left', vertical='center')
        for r, values in enumerate(rows, start + 1):
            for col, value in enumerate(values, 1):
                cell = sheet.cell(row=r, column=col, value=value)
                cell.border = box
                cell.alignment = Alignment(horizontal='right' if col > numeric_from else 'left', vertical='top',
                                           wrap_text=True)
                if (r - start) % 2 == 0:
                    cell.fill = zebra
        end = start + len(rows)
        if totals:
            end += 1
            for col, value in enumerate(totals, 1):
                cell = sheet.cell(row=end, column=col, value=value)
                cell.font, cell.fill, cell.border = Font(bold=True), total_fill, box
                cell.alignment = Alignment(horizontal='right' if col > numeric_from else 'left')
        for col, width in enumerate(widths or [], 1):
            sheet.column_dimensions[get_column_letter(col)].width = width
        return end + 2

    def section(sheet, row, text):
        sheet.cell(row=row, column=1, value=text).font = Font(bold=True, size=12, color=FOREST)
        return row + 1

    def lines(sheet, row, items, numbered=False):
        for number, text in enumerate(items, 1):
            sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
            cell = sheet.cell(row=row, column=1, value=f'{number}.  {text}' if numbered else f'•  {text}')
            cell.alignment = Alignment(wrap_text=True, vertical='top')
            sheet.row_dimensions[row].height = 30 if len(text) > 90 else 16
            row += 1
        return row + 1

    book = Workbook()
    sheet = book.active
    sheet.title = 'Summary'

    if not _is_period_report(report):
        row = title_block(sheet, 'Booking report', 1)
        for text in report.body.splitlines():
            sheet.cell(row=row, column=1, value=text)
            row += 1
        sheet.column_dimensions['A'].width = 110
    else:
        data = report.data
        guide, msgs, reviews = data['guide'], data['messages'], data['reviews']
        row = title_block(sheet, f'{data["period_name"]} report · {data["label"]}', 4)
        row = lines(sheet, section(sheet, row, '1. Summary'), data['highlights'])
        row = table(sheet, ['Measure', data['label'], data['previous_label'], 'Change'],
                    [[c['label'], c['value'], c['previous'], _change(c)] for c in data['comparison']],
                    section(sheet, row, '2. Key figures'))
        row = table(sheet, ['Measure', 'Value'], [
            ['Visit times offered', guide['offered']], ['Visit times booked', guide['booked']],
            ['Share of times booked', f'{guide["usage"]}%'], ['Morning visits (09:00)', guide['morning']],
            ['Afternoon visits (14:00)', guide['afternoon']]], section(sheet, row, "3. The guide's time"))
        row = table(sheet, ['Measure', 'Value'], [
            ['Messages received', msgs['received']], ['Messages answered', msgs['answered']],
            ['Messages still waiting (now)', msgs['waiting_now']], ['New reviews', reviews['count']],
            ['Average rating (out of 5)', reviews['average'] or '–']], section(sheet, row, '4. Messages and reviews'))
        lines(sheet, section(sheet, row, '5. Recommendations'), data['actions'], numbered=True)
        for col, width in enumerate([34, 24, 24, 12], 1):
            sheet.column_dimensions[get_column_letter(col)].width = width

        visits = book.create_sheet('Visits')
        start = title_block(visits, 'Visit log', 7)
        rows = [[v['reference'], v['day'], v['start'], v['place'], ', '.join(v['extras']) or '–', v['guests'],
                 v['status_label']] for v in data['visits']]
        table(visits, ['Reference', 'Date', 'Start', 'Place', 'Extra places', 'Guests', 'Status'], rows, start,
              totals=['Total', '', '', f'{len(rows)} visit(s)', '', sum(v['guests'] for v in data['visits']), ''],
              numeric_from=5, widths=[13, 13, 8, 30, 30, 9, 26])
        visits.freeze_panes = visits.cell(row=start + 1, column=1)

        places = book.create_sheet('Places')
        start = title_block(places, 'Visits by place', 4)
        table(places, ['Place', 'Visits', 'Guests', 'Added as an extra place'],
              [[x['name'], x['visits'], x['guests'], x['as_extra']] for x in data['places']], start,
              totals=['Total', sum(x['visits'] for x in data['places']), sum(x['guests'] for x in data['places']),
                      sum(x['as_extra'] for x in data['places'])], widths=[34, 10, 10, 24])
        places.freeze_panes = places.cell(row=start + 1, column=1)

        if data['days']:
            days = book.create_sheet('Days')
            start = title_block(days, 'Day by day', 5)
            table(days, ['Date', 'Visits', 'Guests', 'Visit times offered', 'Visit times still free'],
                  [[d['label'], d['visits'], d['guests'], d['offered'], d['free']] for d in data['days']], start,
                  totals=['Total'] + [sum(d[k] for d in data['days']) for k in ('visits', 'guests', 'offered', 'free')],
                  widths=[16, 10, 10, 20, 22])
            days.freeze_panes = days.cell(row=start + 1, column=1)

    for each in book.worksheets:
        each.sheet_view.showGridLines = False
        each.page_setup.orientation = 'landscape'
        each.page_setup.fitToWidth = 1
    out = BytesIO()
    book.save(out)
    return out.getvalue()


# ---------- PDF ----------

def to_pdf(report, site_name='Explore Rwanda', url='', contact=''):
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (KeepTogether, ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer,
                                    Table, TableStyle)

    forest, green, gold = (colors.HexColor('#' + c) for c in (FOREST, GREEN, GOLD))
    soft, line, muted = (colors.HexColor('#' + c) for c in (SOFT, LINE, MUTED))
    base = getSampleStyleSheet()['BodyText']
    body = ParagraphStyle('body', parent=base, fontName='Helvetica', fontSize=9.5, leading=13.5)
    small = ParagraphStyle('small', parent=body, fontSize=8, leading=10.5, textColor=muted)
    small_bold = ParagraphStyle('smallb', parent=small, fontName='Helvetica-Bold')
    cell = ParagraphStyle('cell', parent=body, fontSize=9, leading=11.5)
    cell_right = ParagraphStyle('cellr', parent=cell, alignment=TA_RIGHT)
    cell_bold = ParagraphStyle('cellb', parent=cell, fontName='Helvetica-Bold')
    cell_bold_right = ParagraphStyle('cellbr', parent=cell_bold, alignment=TA_RIGHT)
    head = ParagraphStyle('head', parent=cell, fontName='Helvetica-Bold', textColor=colors.white)
    head_right = ParagraphStyle('headr', parent=head, alignment=TA_RIGHT)
    title = ParagraphStyle('title', parent=body, fontName='Helvetica-Bold', fontSize=20, leading=24, textColor=forest)
    h2 = ParagraphStyle('h2', parent=body, fontName='Helvetica-Bold', fontSize=12.5, leading=16, textColor=forest,
                        spaceBefore=14, spaceAfter=7)
    width = A4[0] - 36 * mm

    def p(text, style=body):
        return Paragraph(escape(str(text)), style)

    def grid(header, rows, widths, numeric_from=1, totals=None):
        """A table with a dark heading row, light rows in turn, and number columns aligned right."""
        def row_cells(values, plain, right):
            return [p(v, right if i >= numeric_from else plain) for i, v in enumerate(values)]
        cells = [row_cells(header, head, head_right)] + [row_cells(r, cell, cell_right) for r in rows]
        if totals:
            cells.append(row_cells(totals, cell_bold, cell_bold_right))
        table = Table(cells, colWidths=[width * w for w in widths], repeatRows=1)
        style = [
            ('BACKGROUND', (0, 0), (-1, 0), forest),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, soft]),
            ('LINEBELOW', (0, 0), (-1, -1), 0.4, line),
            ('BOX', (0, 0), (-1, -1), 0.6, line),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 5), ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
            ('LEFTPADDING', (0, 0), (-1, -1), 7), ('RIGHTPADDING', (0, 0), (-1, -1), 7),
        ]
        if totals:
            style += [('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#E3EFE8')),
                      ('LINEABOVE', (0, -1), (-1, -1), 1, forest)]
        table.setStyle(TableStyle(style))
        return table

    def key_figures(rows):
        """Figure boxes, three to a row: the name, the value, and the change on the period before."""
        value_style = ParagraphStyle('kv', parent=body, fontName='Helvetica-Bold', fontSize=20, leading=24, textColor=forest)
        boxes = []
        for row in rows:
            change = row['change']
            if change is None:
                note = f'before: {row["previous"]}'
            else:
                tint = '#1F8A5B' if change > 0 else '#B4473A' if change < 0 else '#5B6B63'
                arrow = 'up' if change > 0 else 'down' if change < 0 else 'same'
                note = f'<font color="{tint}"><b>{arrow} {abs(change)}%</b></font> vs {row["previous"]}'
            boxes.append([p(row['label'].upper(), small_bold), Paragraph(str(row['value']), value_style),
                          Paragraph(note, small)])
        grid_rows = [boxes[i:i + 3] for i in range(0, len(boxes), 3)]
        grid_rows[-1] += [''] * (3 - len(grid_rows[-1]))
        table = Table(grid_rows, colWidths=[width / 3] * 3)
        table.setStyle(TableStyle([
            ('BOX', (0, 0), (-1, -1), 0.6, line), ('INNERGRID', (0, 0), (-1, -1), 0.6, line),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('TOPPADDING', (0, 0), (-1, -1), 8), ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
            ('LEFTPADDING', (0, 0), (-1, -1), 10),
        ]))
        return table

    def bullets(items, numbered=False):
        return ListFlowable([ListItem(p(text), leftIndent=14) for text in items],
                            bulletType='1' if numbered else 'bullet', start=None if numbered else '•',
                            bulletFontSize=9, leftIndent=14, bulletColor=green)

    data = report.data or {}
    period_line = f'{data["period_name"]} report · {data["label"]}' if data.get('period') else 'Booking report'

    def page_frame(canvas, doc):
        """Header band and footer on every page."""
        page_w, page_h = A4
        canvas.saveState()
        canvas.setFillColor(forest)
        canvas.rect(0, page_h - 16 * mm, page_w, 16 * mm, stroke=0, fill=1)
        canvas.setFillColor(gold)
        canvas.rect(0, page_h - 16.8 * mm, page_w, 0.8 * mm, stroke=0, fill=1)
        canvas.setFillColor(colors.white)
        canvas.setFont('Helvetica-Bold', 11)
        canvas.drawString(18 * mm, page_h - 10 * mm, site_name[:60])
        canvas.setFont('Helvetica', 9)
        canvas.drawRightString(page_w - 18 * mm, page_h - 10 * mm, period_line[:70])
        canvas.setStrokeColor(line)
        canvas.line(18 * mm, 13 * mm, page_w - 18 * mm, 13 * mm)
        canvas.setFillColor(muted)
        canvas.setFont('Helvetica', 7.5)
        canvas.drawString(18 * mm, 9 * mm, f'Internal report · created {_created(report)} · booking references only, '
                                           'no customer contact details')
        canvas.drawRightString(page_w - 18 * mm, 9 * mm, f'Page {doc.page}')
        canvas.restoreState()

    # Cover block: the title and its facts on the left, the QR code on the right.
    facts = [['Period', data.get('label', f'Last {report.period_days} days')],
             ['Compared with', data.get('previous_label', '–')],
             ['Prepared by', _author(report)],
             ['Created', _created(report)]]
    if contact:
        facts.append(['Contact', contact])
    qr_width = 40 * mm if url else 0
    fact_table = Table([[p(k, small_bold), p(v, cell)] for k, v in facts],
                       colWidths=[30 * mm, width - 30 * mm - qr_width])
    fact_table.setStyle(TableStyle([('LEFTPADDING', (0, 0), (-1, -1), 0), ('TOPPADDING', (0, 0), (-1, -1), 2),
                                    ('BOTTOMPADDING', (0, 0), (-1, -1), 2), ('VALIGN', (0, 0), (-1, -1), 'TOP')]))
    left = [p(report.title, title), Spacer(1, 6), fact_table]
    if url:
        right = [qr_drawing(url, 30 * mm), p('Scan to open this report online', ParagraphStyle('qc', parent=small, alignment=TA_CENTER))]
        cover = Table([[left, right]], colWidths=[width - qr_width, qr_width])
    else:
        cover = Table([[left]], colWidths=[width])
    cover.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('ALIGN', (-1, 0), (-1, 0), 'CENTER'),
                               ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                               ('LINEBELOW', (0, 0), (-1, -1), 1.2, gold), ('BOTTOMPADDING', (0, 0), (-1, -1), 10)]))
    story = [cover, Spacer(1, 6)]

    if not _is_period_report(report):
        story.append(p('Report', h2))
        story += [p(text) if text.strip() else Spacer(1, 5) for text in report.body.splitlines()[1:]]
    else:
        guide, msgs, revs = data['guide'], data['messages'], data['reviews']
        number = iter(range(1, 20))

        story.append(p(f'{next(number)}. Summary', h2))
        if data.get('ai_summary'):
            story += [p(data['ai_summary']), Spacer(1, 4)]
        story.append(bullets(data['highlights']))

        story.append(KeepTogether([p(f'{next(number)}. Key figures', h2), key_figures(data['comparison'])]))

        story.append(KeepTogether([
            p(f"{next(number)}. The guide's time", h2),
            grid(['Measure', 'Value'], [
                ['Visit times offered', guide['offered']], ['Visit times booked', guide['booked']],
                ['Share of times booked', f'{guide["usage"]}%'], ['Morning visits (09:00)', guide['morning']],
                ['Afternoon visits (14:00)', guide['afternoon']]], [0.7, 0.3])]))

        if data['places']:
            story.append(KeepTogether([
                p(f'{next(number)}. Visits by place', h2),
                grid(['Place', 'Visits', 'Guests', 'Added as extra'],
                     [[x['name'], x['visits'], x['guests'], x['as_extra']] for x in data['places']],
                     [0.46, 0.18, 0.18, 0.18],
                     totals=['Total', sum(x['visits'] for x in data['places']), sum(x['guests'] for x in data['places']),
                             sum(x['as_extra'] for x in data['places'])])]))

        if data['days']:
            story.append(p(f'{next(number)}. Day by day', h2))
            story.append(grid(['Date', 'Visits', 'Guests', 'Times offered', 'Times free'],
                              [[d['label'], d['visits'], d['guests'], d['offered'], d['free']] for d in data['days']],
                              [0.32, 0.17, 0.17, 0.17, 0.17],
                              totals=['Total'] + [sum(d[k] for d in data['days']) for k in ('visits', 'guests', 'offered', 'free')]))

        story.append(p(f'{next(number)}. Visit log', h2))
        if data['visits']:
            story.append(grid(['Reference', 'Date', 'Start', 'Places', 'Guests', 'Status'],
                              [[v['reference'], v['day'], v['start'] or '–', ' → '.join([v['place']] + v['extras']),
                                v['guests'], v['status_label']] for v in data['visits']],
                              [0.14, 0.13, 0.08, 0.34, 0.10, 0.21], numeric_from=4,
                              totals=['Total', '', '', f'{len(data["visits"])} visit(s)',
                                      sum(v['guests'] for v in data['visits']), '']))
        else:
            story.append(p('No visits in this period.', small))

        story.append(KeepTogether([
            p(f'{next(number)}. Messages and reviews', h2),
            grid(['Measure', 'Value'], [
                ['Messages received', msgs['received']], ['Messages answered', msgs['answered']],
                ['Messages still waiting (now)', msgs['waiting_now']], ['New reviews', revs['count']],
                ['Average rating (out of 5)', revs['average'] or '–']], [0.7, 0.3])]))

        story.append(KeepTogether([p(f'{next(number)}. Recommendations', h2), bullets(data['actions'], numbered=True)]))

    gap = 0.05 * width
    sign = Table([[p('Prepared by', small), '', p('Checked by', small), '', p('Date', small)], [''] * 5],
                 colWidths=[(width - 2 * gap) / 3, gap, (width - 2 * gap) / 3, gap, (width - 2 * gap) / 3],
                 rowHeights=[None, 14 * mm])
    sign.setStyle(TableStyle([('LINEBELOW', (0, 1), (0, 1), 0.6, muted), ('LINEBELOW', (2, 1), (2, 1), 0.6, muted),
                              ('LINEBELOW', (4, 1), (4, 1), 0.6, muted), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                              ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))
    story += [Spacer(1, 16), KeepTogether([sign])]

    out = BytesIO()
    SimpleDocTemplate(out, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=24 * mm,
                      bottomMargin=18 * mm, title=report.title, author=site_name).build(
        story, onFirstPage=page_frame, onLaterPages=page_frame)
    return out.getvalue()
