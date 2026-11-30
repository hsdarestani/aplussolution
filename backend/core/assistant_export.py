import csv
from io import BytesIO, StringIO
from xml.sax.saxutils import escape

from django.conf import settings
from django.http import HttpResponse
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle


COLUMNS = {
    'date': 'Datum', 'period': 'Zeitraum', 'name': 'Name', 'start': 'Beginn', 'end': 'Ende',
    'customer': 'Kunde', 'event': 'Veranstaltung', 'role': 'Funktion', 'source': 'Nachweis',
    'entry_approved': 'Zeiteintrag freigegeben', 'change': 'Änderung', 'change_time': 'Protokolliert am',
    'record_type': 'Datentyp', 'status': 'Schichtstatus', 'assignment': 'Besetzung',
    'gross_minutes': 'Brutto (Min.)', 'break_minutes': 'Pause (Min.)', 'net_minutes': 'Netto (Min.)',
    'break_source': 'Pausenquelle', 'worked_shifts': 'Geleistete Schichten', 'working_days': 'Arbeitstage',
    'entries': 'Zeiteinträge', 'average_minutes': 'Ø Netto/Tag (Min.)', 'unlinked_entries': 'Ohne Schichtbezug',
    'historical_entries': 'Importierte Nachweise', 'pending_entries_included': 'Offene Nachweise',
    'employment_date': 'Eintrittsdatum', 'employment_date_verified': 'Eintritt geprüft',
    'first_working_day': 'Erster erfasster Arbeitstag', 'actual_hours': 'Ist (Std.)', 'target_hours': 'Soll (Std.)',
    'difference_hours': 'Differenz (Std.)', 'balance_hours': 'Saldo (Std.)',
    'balance_open': 'Monat offen', 'target_verified': 'Sollwert belegt', 'change_count': 'Protokollierte Änderungen', 'scheduled_slots': 'Geplante Stellen',
    'open_slots': 'Offene Stellen', 'unassigned_slots': 'Unbesetzte Stellen', 'planned_minutes': 'Plan (Min.)',
    'actual_minutes': 'Ist (Min.)', 'employees_without_shift': 'Mitarbeiter ohne Schicht',
}
WARNINGS = {
    'pending': 'Offene Zeiteinträge ausgeschlossen', 'incomplete': 'Unvollständige Zeiteinträge ausgeschlossen',
    'cancelled_link': 'Zeiteinträge mit stornierter Schicht ausgeschlossen',
    'invalid_duration': 'Ungültige Zeit- oder Pausenangaben ausgeschlossen',
    'overlaps': 'Überlappende Zeiteinträge in den Summen', 'missing_break': 'Pausenangabe fehlt',
    'planned_break': 'Pause aus dem Dienstplan übernommen', 'missing_customer': 'Zeiteinträge ohne Kundenbezug ausgeschlossen', 'unlinked_entries': 'Zeiteinträge ohne Veranstaltungsnummer', 'missing_shift': 'Schicht zum Audit-Eintrag nicht mehr vorhanden',
}


def table(rows, keys=None):
    if keys is None:
        available = {key for row in rows for key in row}
        keys = [key for key in COLUMNS if key in available]
    return [[COLUMNS[key] for key in keys], *[[row.get(key) for key in keys] for row in rows]] if keys else []


def safe_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@', '\t', '\r')):
        return "'" + value
    return value


def report_response(format_name, plan, result):
    metadata = [
        ['Quelle', result['source']],
        ['Zeitraum (Europe/Berlin, Startdatum)', f"{plan.get('start') or 'Offen'} – {plan.get('end') or 'Offen'}"],
        ['Abruf', result['as_of']],
        ['Letzte Änderung der einbezogenen Datensätze', result['freshness']],
    ]
    for label, key in [('Mitarbeiter', 'employees'), ('Kunde', 'customer'), ('Veranstaltung', 'event'),
                       ('Funktion', 'role'), ('Freigabe', 'approval'), ('Planstatus', 'schedule_status'), ('Gruppierung', 'group')]:
        if plan.get(key):
            value = plan[key]
            metadata.append([label, ', '.join(value) if isinstance(value, list) else value])
    metadata.extend([WARNINGS[key], value] for key, value in result['warnings'].items())
    summaries, records = table(result['totals']), table(result['rows'])
    if format_name == 'csv':
        output = StringIO()
        writer = csv.writer(output, delimiter=';')
        for row in (*metadata, [], *summaries, [], *records):
            writer.writerow([safe_cell(value) for value in row])
        response = HttpResponse(output.getvalue().encode('utf-8-sig'), content_type='text/csv; charset=utf-8')
    elif format_name == 'xlsx':
        output = BytesIO()
        workbook = Workbook(write_only=True)
        for name, rows in [('Bericht', metadata), ('Summen', summaries), ('Nachweise', records)]:
            sheet = workbook.create_sheet(name)
            for row in rows:
                cells = [WriteOnlyCell(sheet, value=value) for value in row]
                for cell, value in zip(cells, row):
                    if isinstance(value, str):
                        cell.data_type = 's'
                sheet.append(cells)
        workbook.save(output)
        response = HttpResponse(output.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    else:
        output = BytesIO()
        doc = SimpleDocTemplate(output, pagesize=landscape(A4), title='KI-Assistent | Bericht', author=settings.COMPANY_NAME)
        styles = getSampleStyleSheet()
        story = [Paragraph(escape(settings.COMPANY_NAME), styles['Title']), Paragraph('Bericht des KI-Assistenten', styles['Heading2'])]
        for key, value in metadata:
            story.append(Paragraph(escape(f'{key}: {value}'), styles['Normal']))
        for label, section, rows in [('Summen', summaries, result['totals']), ('Nachweise', records, result['rows'])]:
            if not section:
                continue
            story += [Spacer(1, 12), Paragraph(label, styles['Heading2'])]
            # Split wide reports into column groups so the PDF remains legible.
            keys = [key for key in COLUMNS if COLUMNS[key] in section[0]]
            for start in range(0, len(keys), 7):
                columns = keys[start:start + 7]
                if start and keys[0] not in columns:
                    columns.insert(0, keys[0])
                values = [[Paragraph(escape(str(value if value is not None else '')), styles['BodyText']) for value in row]
                          for row in table(rows, columns)]
                grid = LongTable(values, repeatRows=1, colWidths=[doc.width / len(columns)] * len(columns))
                grid.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#dce8fb')),
                                          ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f2f6fb')]),
                                          ('VALIGN', (0, 0), (-1, -1), 'TOP')]))
                story.extend([grid, Spacer(1, 10)])
        doc.build(story)
        response = HttpResponse(output.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="Aplus-Bericht.{format_name}"'
    response['Cache-Control'] = 'private, no-store'
    return response
