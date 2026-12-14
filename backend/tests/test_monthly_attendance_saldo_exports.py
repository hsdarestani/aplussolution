"""Single-month work-time PDF and explicit signed saldo presentation."""
import csv
import io
from datetime import date, datetime, timedelta
from decimal import Decimal
from urllib.parse import unquote

import pytest
from django.utils import timezone
from docx import Document
from openpyxl import load_workbook
from pypdf import PdfReader

from core.models import TimeEntry, WorkingTimeAccountRecord
from core.working_time import (
    export_csv, export_xlsx, signed_saldo, worker_pdf, worker_docx,
)


def sample_record(worker_user):
    return WorkingTimeAccountRecord.objects.create(
        worker=worker_user.worker_profile,
        year_month=date(2026, 9, 1),
        ist_hours=Decimal('8.00'),
        soll_hours=Decimal('7.00'),
        paid_total_hours=Decimal('7.00'),
        difference_hours=Decimal('1.00'),
        saldo_cumulative=Decimal('1.00'),
        raw_entries=[{
            'id': 'time-1',
            'clock_in': '2026-09-05T08:15:00+02:00',
            'clock_out': '2026-09-05T16:45:00+02:00',
            'local_clock_in': '2026-09-05T08:15:00+02:00',
            'local_clock_out': '2026-09-05T16:45:00+02:00',
            'planned_start': '2026-09-05T08:00:00+02:00',
            'planned_end': '2026-09-05T17:00:00+02:00',
            'break_minutes': 30,
            'worked_minutes': 480,
            'saturday_minutes': 120,
            'sunday_minutes': 0,
            'holiday_minutes': 0,
        }],
    )


def pdf_text(content):
    return '\n'.join(page.extract_text() for page in PdfReader(io.BytesIO(content)).pages)


def test_signed_saldo_explicit_sign_for_positive_negative_and_zero():
    assert signed_saldo('1.03') == '+1,03'
    assert signed_saldo('-13.29') == '-13,29'
    assert signed_saldo('0') == '+0,00'


@pytest.mark.django_db
def test_single_month_employee_pdf_columns_and_filename(auth_admin, worker_user):
    record = sample_record(worker_user)
    result = auth_admin.get(
        f'/api/working-time/attendance-pdf/{worker_user.worker_profile.pk}/?month=2026-09'
    )
    assert result.status_code == 200
    assert result['Content-Type'] == 'application/pdf'
    assert result.content[:4] == b'%PDF'
    filename = unquote(result['Content-Disposition'].split("filename*=UTF-8''")[1])
    assert filename == 'Arbeitszeitnachweis - Anna Becker - September 2026.pdf'
    text = pdf_text(result.content)
    for word in ('Arbeitszeitnachweis', 'September 2026', 'Datum', 'Soll', 'Ist',
                 'Pause', 'Netto', 'Sa.', 'So.', 'Feiertag', 'Gesamt'):
        assert word in text
    assert '05.09.2026' in text
    assert '08:00 - 17:00' in text
    assert '08:15 - 16:45' in text
    assert '30 Min.' in text
    assert '8:00' in text
    assert '2:00' in text
    assert '0:00' in text


@pytest.mark.django_db
def test_monthly_pdf_includes_later_approved_native_entries_even_if_snapshot_is_stale(
    auth_admin, worker_user
):
    record = sample_record(worker_user)
    record.source = 'aplus_time_entries'
    worker = worker_user.worker_profile
    tz = timezone.get_current_timezone()

    def timestamp(day, hour, minute):
        return timezone.make_aware(datetime(2026, 9, day, hour, minute), tz)

    historical = TimeEntry.objects.create(
        worker=worker,
        clock_in=timestamp(5, 8, 15),
        clock_out=timestamp(5, 16, 45),
        break_minutes=30,
        approved=True,
        wiw_time_id='wiw-verified-september-5',
    )
    record.raw_entries[0]['id'] = str(historical.id)
    record.save(update_fields=['raw_entries', 'source'])

    for day, start_h, start_m, end_h, end_m, break_minutes, approved in (
        (16, 15, 30, 21, 0, 0, True),
        (23, 11, 30, 20, 0, 45, True),
        (24, 9, 0, 16, 0, 30, False),
    ):
        TimeEntry.objects.create(
            worker=worker,
            clock_in=timestamp(day, start_h, start_m),
            clock_out=timestamp(day, end_h, end_m),
            break_minutes=break_minutes,
            approved=approved,
        )

    result = auth_admin.get(
        f'/api/working-time/attendance-pdf/{worker.pk}/?month=2026-09'
    )
    assert result.status_code == 200
    content = pdf_text(result.content)
    assert '05.09.2026' in content
    assert '16.09.2026' in content
    assert '23.09.2026' in content
    assert '24.09.2026' not in content
    assert '21:15' in content  # 8:00 + 5:30 + 7:45 from live approved evidence
    assert 'gespeicherte Monatskonto' in content
    record.refresh_from_db()
    assert len(record.raw_entries) == 1  # PDF GET cannot alter financial ledger
    assert record.ist_hours == Decimal('8.00')


@pytest.mark.django_db
def test_monthly_pdf_requires_admin_and_valid_month(auth_admin, auth_worker, auth_client, worker_user):
    worker_id = worker_user.worker_profile.pk
    path = f'/api/working-time/attendance-pdf/{worker_id}/'
    assert auth_worker.get(path + '?month=2026-09').status_code == 403
    assert auth_client.get(path + '?month=2026-09').status_code == 403
    assert auth_admin.get(path + '?month=2026-13').status_code == 400
    assert auth_admin.get(path + '?month=2026-09%20junk').status_code == 400
    assert auth_admin.get(path + '?month=2026-09').status_code == 404


@pytest.mark.django_db
def test_worker_pdf_word_csv_xlsx_keep_signed_saldo_without_changing_numeric_cells(worker_user):
    record = sample_record(worker_user)
    queryset = WorkingTimeAccountRecord.objects.filter(pk=record.pk)
    pdf = pdf_text(worker_pdf(worker_user.worker_profile, queryset))
    assert '+1,00' in pdf
    assert 'Auszahlung' in pdf
    assert 'Soll' not in pdf
    assert 'Overview' in pdf
    assert 'Bezahlt' in pdf
    assert 'Überstunden' in pdf
    assert '08:15' in pdf
    assert '16:45' in pdf
    assert '30 Min.' in pdf
    pages = PdfReader(io.BytesIO(worker_pdf(worker_user.worker_profile, queryset))).pages
    assert len(pages) == 2
    assert all(float(page.mediabox.width) > float(page.mediabox.height) for page in pages)
    doc = Document(io.BytesIO(worker_docx(worker_user.worker_profile, queryset)))
    word_cells = '\n'.join(cell.text for table in doc.tables for row in table.rows for cell in row.cells)
    assert '+1,00' in word_cells
    assert 'Auszahlungsbetrag €' in word_cells
    assert 'Soll' in word_cells
    csv_content = export_csv(queryset).content.decode('utf-8-sig')
    csv_rows = list(csv.reader(io.StringIO(csv_content), delimiter=';'))
    assert csv_rows[1][8] == '+1,00'
    assert csv_rows[1][13] == '+1,00'
    workbook = load_workbook(io.BytesIO(export_xlsx(queryset).content))
    sheet = workbook['Arbeitszeitkonto']
    assert sheet['I2'].value == 1
    assert sheet['I2'].number_format == '+0.00;-0.00;+0.00'
    assert sheet['N2'].value == 1
    assert sheet['N2'].number_format == '+0.00;-0.00;+0.00'


def test_compact_employee_pdf_has_one_page_per_month_and_no_false_payment_evidence():
    from core.employee_overview_pdf import render_employee_overview

    months = []
    for number in range(2, 7):
        months.append({
            'period': date(2026, number, 1),
            'ist': Decimal('30.00'),
            'paid': Decimal('25.00') if number != 6 else None,
            'balance': Decimal('5.00'),
            'salary': number == 6,
            'payout': Decimal('400.00') if number != 6 else None,
            'net': Decimal('390.00') if number == 2 else None,
            'entries': [{
                'date': f'05.{number:02d}.2026',
                'client': 'Beispielkunde & Standort',
                'start': '08:00', 'end': '14:00', 'pause': 0, 'hours': '6:00',
            }] if number != 6 else [],
            'review_count': 0,
        })
    pdf = render_employee_overview('Testperson', 'Minijob', '2024-10-01', months)
    pages = PdfReader(io.BytesIO(pdf)).pages
    assert len(pages) == 6
    assert all(float(page.mediabox.width) > float(page.mediabox.height) for page in pages)
    overview = pages[0].extract_text()
    assert 'Overview' in overview
    assert '150,00' in overview
    assert '+25,00' in overview
    assert '1.600,00 €' in overview
    assert '4/5 Monate' in overview
    assert 'Differenz prüfen' in overview
    assert 'Soll' not in overview
    for page, month in zip(pages[1:], ('Februar', 'März', 'April', 'Mai', 'Juni')):
        assert f'{month} 2026' in page.extract_text()
    assert 'Beispielkunde & Standort' in pages[1].extract_text()
    assert 'Auszahlung nicht belegt' in pages[-1].extract_text()
    assert 'Keine einzelnen Arbeitszeiten' in pages[-1].extract_text()


def test_compact_employee_pdf_empty_period_is_valid():
    from core.employee_overview_pdf import render_employee_overview

    pages = PdfReader(io.BytesIO(render_employee_overview('Testperson', '', '', []))).pages
    assert len(pages) == 1
    assert 'Keine Monatsdaten' in pages[0].extract_text()


def test_employee_overview_running_balance_and_monthly_delta():
    from core.employee_overview_pdf import render_employee_overview

    balances = [Decimal('2.00'), Decimal('-5.00'), Decimal('0.00'), Decimal('4.00'), None, Decimal('2.00')]
    months = [
        {'period': date(2026, i, 1), 'ist': Decimal('30.00'),
         'paid': Decimal('30.00'), 'balance': balance, 'salary': False,
         'payout': None, 'net': None, 'entries': [], 'review_count': 0}
        for i, balance in enumerate(balances, 1)
    ]
    pages = PdfReader(io.BytesIO(render_employee_overview('Testperson', '', '', months[::-1]))).pages
    overview = pages[0].extract_text()
    assert 'Kumulierter Stundensaldo' in overview
    assert 'Monat +/- (Std.)' in overview
    import re
    # Row text order: monthly label, actual, paid, payout, cumulative, delta.
    assert re.search(r'Januar\s+30,00\s+30,00\s+–\s+\+2,00\s+\+2,00', overview)
    assert re.search(r'Februar\s+30,00\s+30,00\s+–\s+-3,00\s+-5,00', overview)
    assert re.search(r'März\s+30,00\s+30,00\s+–\s+-3,00\s+0,00', overview)
    assert re.search(r'April\s+30,00\s+30,00\s+–\s+\+1,00\s+\+4,00', overview)
    assert re.search(r'Juni\s+30,00\s+30,00\s+–\s+–\s+\+2,00', overview)
    assert '-5,00' in pages[2].extract_text()
