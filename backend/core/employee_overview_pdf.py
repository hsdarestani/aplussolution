"""Read-only, compact employee report for management; the Word audit stays detailed."""
from datetime import date
from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INK = colors.HexColor('#172220')
MUTED = colors.HexColor('#53615E')
PALE = colors.HexColor('#F2F5F4')
STRIPE = colors.HexColor('#F8F9F9')
RULE = colors.HexColor('#D6DEDA')
GOLD = colors.HexColor('#A47C2C')
POSITIVE = colors.HexColor('#187344')
NEGATIVE = colors.HexColor('#B42318')
MONTHS = ('', 'Januar', 'Februar', 'März', 'April', 'Mai', 'Juni',
          'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember')


def _number(value):
    return f'{Decimal(str(value)):,.2f}'.replace(',', '@').replace('.', ',').replace('@', '.')


def _signed(value):
    return ('+' if value > 0 else '') + _number(value)


def _money(value):
    return '–' if value is None else _number(value) + ' €'


def _hours(value):
    return '–' if value is None else _number(value) + ' Std.'


def _month(period):
    return f'{MONTHS[period.month]} {period.year}'


def _sum_complete(values):
    return sum(values, Decimal('0')) if values and all(v is not None for v in values) else None


def render_employee_overview(name, employment, entry_date, months):
    """Render already prepared payroll evidence, never change or infer ledger values.

    A month contains period, ist, paid, balance, payout, net, entries and notes.
    Missing evidence is represented by None rather than a fabricated zero.
    """
    months = sorted(months, key=lambda month: month['period'])
    width, height = landscape(A4)
    margin = 44
    available = width - 2 * margin - 12  # default Platypus frame insets
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=(width, height),
        leftMargin=margin, rightMargin=margin, topMargin=46, bottomMargin=43,
        title='Arbeitszeitübersicht', author='A+ Solution',
    )
    styles = {
        'title': ParagraphStyle('overview-title', fontName='Helvetica-Bold', fontSize=30, leading=34, textColor=INK),
        'meta': ParagraphStyle('overview-meta', fontName='Helvetica', fontSize=11, leading=14, textColor=MUTED),
        'section': ParagraphStyle('overview-section', fontName='Helvetica-Bold', fontSize=13, leading=16, textColor=INK),
        'label': ParagraphStyle('overview-label', fontName='Helvetica-Bold', fontSize=11, leading=13, textColor=MUTED),
        'value': ParagraphStyle('overview-value', fontName='Helvetica-Bold', fontSize=25, leading=29, textColor=INK),
        'sub': ParagraphStyle('overview-sub', fontName='Helvetica', fontSize=9, leading=11, textColor=MUTED),
        'note': ParagraphStyle('overview-note', fontName='Helvetica', fontSize=8, leading=10, textColor=MUTED),
    }

    def para(value, style):
        return Paragraph(escape(str(value)), styles[style])

    def title(text, subtitle):
        return [para(text, 'title'), Spacer(1, 3), para(subtitle, 'meta'), Spacer(1, 16)]

    def cards(ist, paid, balance, payment_text):
        labels = ('Ist', 'Bezahlt*', 'Überstunden')
        values = (_hours(ist), _hours(paid), '–' if balance is None else _signed(balance) + ' Std.')
        subs = ('Gearbeitete Stunden', payment_text, 'Stundensaldo')
        card_width = (available - 28) / 3
        cells = []
        for index, (label, value, sub) in enumerate(zip(labels, values, subs)):
            card = Table(
                [[para(label, 'label')], [para(value, 'value')], [para(sub, 'sub')]],
                colWidths=[card_width], rowHeights=[20, 32, 24],
            )
            card.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, -1), PALE),
                ('LINEBEFORE', (0, 0), (0, -1), 2.5, GOLD if index == 2 else RULE),
                ('LEFTPADDING', (0, 0), (-1, -1), 13),
                ('RIGHTPADDING', (0, 0), (-1, -1), 8),
                ('TOPPADDING', (0, 0), (-1, -1), 0),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ]))
            if cells:
                cells.append('')
            cells.append(card)
        group = Table([cells], colWidths=[card_width, 14, card_width, 14, card_width])
        group.setStyle(TableStyle([
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
            ('TOPPADDING', (0, 0), (-1, -1), 0),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ]))
        return group

    def data_table(headers, rows, fractions, right_columns, compact=False, bold_last=False, signed_delta_column=None):
        font_size = 8.5 if compact else 11
        pad = 2 if compact else 5
        table_data = []
        for i, row in enumerate([headers] + rows):
            cells = []
            for j, value in enumerate(row):
                header = i == 0
                bold = header or (bold_last and j == len(row) - 1)
                text_color = MUTED if header else INK
                if not header and j == signed_delta_column:
                    text_color = POSITIVE if str(value).startswith('+') else NEGATIVE if str(value).startswith('-') else MUTED
                style = ParagraphStyle(
                    'cell', fontName='Helvetica-Bold' if bold else 'Helvetica',
                    fontSize=8.5 if header else font_size,
                    leading=10 if compact or header else 13,
                    textColor=text_color,
                    alignment=TA_RIGHT if j in right_columns else TA_LEFT,
                )
                cells.append(Paragraph(escape(str(value)), style))
            table_data.append(cells)
        result = Table(table_data, colWidths=[available * f for f in fractions], repeatRows=1, hAlign='LEFT')
        result.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), PALE),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, STRIPE]),
            ('LINEBELOW', (0, 1), (-1, -1), .35, RULE),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 11),
            ('RIGHTPADDING', (0, 0), (-1, -1), 11),
            ('TOPPADDING', (0, 0), (-1, -1), pad),
            ('BOTTOMPADDING', (0, 0), (-1, -1), pad),
        ]))
        return result

    def payment_text(value):
        return 'Auszahlung nicht belegt' if value is None else _money(value) + ' Auszahlung lt. Lohnnachweis'

    def mismatch(month):
        payout, net = month['payout'], month['net']
        if payout is None or net is None or payout == net:
            return None
        return f"{_month(month['period'])}: Auszahlung {_money(payout)}; Nettoabrechnung {_money(net)}. Differenz prüfen."

    periods = [m['period'] for m in months]
    years = sorted({p.year for p in periods})
    period_text = (
        _month(periods[0]) if len(periods) == 1
        else f'{_month(periods[0])} bis {_month(periods[-1])}' if periods
        else 'Keine Monatsdaten'
    )
    year_text = ' / '.join(str(y) for y in years) or 'ÜBERSICHT'
    meta_parts = [name, employment, period_text]
    if entry_date:
        try:
            entry_date = date.fromisoformat(str(entry_date)[:10]).strftime('%d.%m.%Y')
        except ValueError:
            pass
        meta_parts.append('Eintritt: ' + str(entry_date))
    story = title('Overview', ' · '.join(p for p in meta_parts if p))
    payments = [m['payout'] for m in months if m['payout'] is not None]
    paid_text = payment_text(sum(payments, Decimal('0'))) if payments else payment_text(None)
    if payments and len(payments) != len(months):
        paid_text = _money(sum(payments, Decimal('0'))) + f' belegt ({len(payments)}/{len(months)} Monate)'
    story.extend([
        cards(_sum_complete([m['ist'] for m in months]), _sum_complete([m['paid'] for m in months]),
              _sum_complete([m['balance'] for m in months]), paid_text),
        Spacer(1, 13), para('Monatliche Übersicht', 'section'), Spacer(1, 9),
    ])
    overview_rows = []
    cumulative = Decimal('0')
    for m in months:
        balance = m['balance']
        # A missing month balance makes subsequent totals incomplete, not zero.
        cumulative = cumulative + balance if cumulative is not None and balance is not None else None
        overview_rows.append([
            MONTHS[m['period'].month] if len(years) == 1 else _month(m['period']),
            _number(m['ist']), '–' if m['paid'] is None else _number(m['paid']),
            _money(m['payout']), '–' if cumulative is None else _signed(cumulative),
            '–' if balance is None else _signed(balance),
        ])
    if overview_rows:
        story.append(data_table(
            ['Monat', 'Ist (Std.)', 'Bezahlt* (Std.)', 'Auszahlung', 'Kumulierter Stundensaldo (Std.)', 'Monat +/- (Std.)'],
            overview_rows, [.18, .12, .15, .17, .23, .15], {1, 2, 3, 4, 5},
            compact=len(months) > 8, bold_last=True, signed_delta_column=5,
        ))
    else:
        story.append(para('Keine Monatsdaten im ausgewählten Zeitraum vorhanden.', 'meta'))
    story.append(Spacer(1, 10))
    story.append(para('* Bezahlt = hinterlegte Abrechnungsstunden; kein Zahlungsnachweis. Monat +/- = gespeicherter Monatssaldo einschließlich etwaiger Korrekturen. Kumulierter Stundensaldo = Summe ab Beginn des ausgewählten Zeitraums; bei fehlendem Monatssaldo nicht vollständig berechenbar.', 'note'))
    if any(m['salary'] for m in months):
        story.append(para('Bei Gehalt richtet sich der Stundensaldo nach der vertraglichen Basis; nicht belegte bezahlte Stunden bleiben leer.', 'note'))
    differences = [mismatch(m) for m in months if mismatch(m)]
    if differences:
        story.append(para(' '.join(differences), 'note'))
    story.append(para('Auszahlungsbeträge laut Lohnnachweis; keine Bestätigung des Bankeingangs.', 'note'))

    for month in months:
        story.append(PageBreak())
        story.extend(title(_month(month['period']), name + ' · Monatsübersicht'))
        story.extend([
            cards(month['ist'], month['paid'], month['balance'], payment_text(month['payout'])),
            Spacer(1, 13), para('Arbeitstage', 'section'), Spacer(1, 9),
        ])
        entries = month['entries']
        show_pause = any(e['pause'] for e in entries)
        headers = ['Datum', 'Kunde / Einsatzort', 'Von', 'Bis', 'Ist (Std:Min)']
        rows = [[e['date'], e['client'], e['start'], e['end'], e['hours']] for e in entries]
        if show_pause:
            headers.insert(4, 'Pause')
            for row, entry in zip(rows, entries):
                row.insert(4, str(entry['pause']) + ' Min.')
        if rows:
            fractions = [.16, .40, .12, .12, .20] if not show_pause else [.15, .33, .12, .12, .12, .16]
            story.append(data_table(headers, rows, fractions, set(range(2, len(headers))),
                                    compact=len(entries) > 10, bold_last=True))
        else:
            story.append(para('Keine einzelnen Arbeitszeiten im Monatskonto hinterlegt.', 'meta'))
        story.append(Spacer(1, 9))
        if mismatch(month):
            story.append(para(mismatch(month), 'note'))
        story.append(para('* Abrechnungsstunden laut Monatskonto; Ist-Zeiten wie erfasst.', 'note'))
        if month['salary']:
            story.append(para('Bei Gehalt: Stundensaldo auf vertraglicher Basis.', 'note'))
        if month['review_count']:
            story.append(para(f"{month['review_count']} Zeitbuchung(en) mit Prüfhinweisen; Einzelheiten im ausführlichen Word-Nachweis.", 'note'))

    def decorate(canvas, current_doc):
        canvas.saveState()
        canvas.setStrokeColor(GOLD)
        canvas.setLineWidth(2)
        canvas.line(margin + 6, height - 31, margin + 34, height - 31)
        canvas.setFillColor(MUTED)
        canvas.setFont('Helvetica-Bold', 9)
        canvas.drawString(margin + 45, height - 34, 'A+ SOLUTION')
        canvas.drawRightString(width - margin - 6, height - 34, 'ARBEITSZEITÜBERSICHT / ' + year_text)
        canvas.setStrokeColor(RULE)
        canvas.setLineWidth(.5)
        canvas.line(margin + 6, 33, width - margin - 6, 33)
        canvas.setFont('Helvetica', 8)
        canvas.drawString(margin + 6, 20, name[:85] + ' | Vertraulich')
        canvas.drawRightString(width - margin - 6, 20, f'{current_doc.page:02d}')
        canvas.restoreState()

    doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return buffer.getvalue()
