"""Weekly editable hotel Stundenzettel based on workers\u0027 recorded times."""
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo
import re

from django.http import HttpResponse, JsonResponse
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, NameObject, NumberObject, TextStringObject
from reportlab.pdfgen import canvas
from reportlab.lib import colors
from rest_framework.decorators import api_view

from .models import Shift
from .schedule_reports import _shift_groups, _manager_required
from .shift_slots import ShiftSlot

BERLIN = ZoneInfo('Europe/Berlin')
GROUPS = {'housekeeping': ('HK', 'HOUSEKEEPING'), 'front_office': ('FO', 'FRONT OFFICE')}
TEMPLATE = Path(__file__).parent / 'assets' / 'stundenzettel-blank.pdf'
# Original form's field positions; 15 rows, with the last available row for totals.
COLUMNS = [(67.01, 68.46), (141.71, 107.30), (255.25, 107.30),
           (368.79, 62.48), (437.51, 62.48), (506.23, 77.42), (589.89, 214.86)]
FIELDS = ['datum', 'vorname', 'nachname', 'start', 'ende', 'stunden', 'bestaetigung']


def parse_week(value):
    if not re.fullmatch(r'\d{4}-W\d{2}', value or ''):
        raise ValueError('Bitte eine gültige Kalenderwoche wählen (JJJJ-Www).')
    return date.fromisocalendar(int(value[:4]), int(value[6:]), 1)


def formatted_hours(hours):
    return format(Decimal(hours).quantize(Decimal('0.01')), 'f').rstrip('0').rstrip('.') or '0'


def decimal_hours(minutes):
    return formatted_hours(Decimal(minutes) / 60)


def displayed_total(rows):
    """Match the visible decimal-hour entries, including rounding per entry."""
    return formatted_hours(sum((Decimal(row['stunden']) for row in rows if str(row['stunden']).strip()), Decimal('0')))


def _rounded_recorded_interval(entry):
    """Round only the Stundenzettel display, always increasing its interval.

    The saved TimeEntry remains unchanged. Start floors to the previous
    15-minute boundary; end ceils to the next boundary (exact boundaries stay
    unchanged). Employee-entered HH:MM is authoritative, so discard sub-minute
    clock noise before rounding. Round in UTC because Berlin UTC offsets are
    multiples of 15 minutes; this also handles DST gaps/folds and overnight
    entries without creating imaginary Berlin local times.
    """
    if not entry or entry.clock_out is None:
        return None
    actual_start_utc = entry.clock_in.astimezone(dt_timezone.utc)
    actual_end_utc = entry.clock_out.astimezone(dt_timezone.utc)
    if actual_end_utc <= actual_start_utc:
        return None
    start_utc = actual_start_utc.replace(second=0, microsecond=0)
    end_utc = actual_end_utc.replace(second=0, microsecond=0)
    first_utc = start_utc - timedelta(minutes=start_utc.minute % 15)
    last_utc = end_utc + timedelta(minutes=(-end_utc.minute) % 15)
    minutes = int((last_utc - first_utc).total_seconds() // 60)
    if minutes <= 0:
        return None
    return first_utc.astimezone(BERLIN), last_utc.astimezone(BERLIN), minutes


def weekly_rows(monday, group):
    start = datetime.combine(monday, time.min, BERLIN)
    end = datetime.combine(monday + timedelta(days=7), time.min, BERLIN)
    # The Dienstplan selects the relevant assignments and hotel. Completed
    # TimeEntries supply IST start/end with outward quarter-hour rounding.
    # Where a worker has no completed TimeEntry for a scheduled shift, use that
    # shift's *exact* PLAN start/end as a visibly identified fallback instead
    # of leaving hours blank. Do not create or modify attendance records.
    # Approval is not a filter for this operational hotel form.
    shifts = Shift.objects.filter(starts_at__gte=start, starts_at__lt=end).exclude(
        status=Shift.Status.CANCELLED,
    ).select_related('worker__user', 'position', 'location', 'client').prefetch_related(
        'slots__worker__user', 'time_entries__worker__user',
    ).order_by('starts_at', 'client__name', 'location__name', 'id')

    hotels = defaultdict(list)
    for shift in shifts:
        if group not in _shift_groups(shift) or shift.ends_at <= shift.starts_at:
            continue

        slots = list(shift.slots.all())
        active_slots = [slot for slot in slots if slot.status != ShiftSlot.Status.CANCELLED]
        if slots:
            assigned = [(slot.worker, str(slot.pk)) for slot in active_slots if slot.worker_id]
        else:
            assigned = [(shift.worker, '')] if shift.worker_id else []

        # One row per employee/shift. Choose the latest completed TimeEntry if
        # duplicates exist, ignoring still-running/incomplete timers. Historical
        # WIW imported entries are included as they are stored in TimeEntry.
        latest_by_worker = {}
        for entry in sorted(
            shift.time_entries.all(),
            key=lambda item: (item.updated_at, str(item.pk)),
        ):
            if _rounded_recorded_interval(entry) is not None:
                latest_by_worker[entry.worker_id] = entry

        # Include recorded employees even if an old slot was later released.
        # Never resurrect a cancelled worker merely from Shift.worker.
        assignments = []
        seen = set()
        for worker, slot_id in assigned:
            if str(worker.pk) not in seen:
                assignments.append((worker, slot_id))
                seen.add(str(worker.pk))
        for entry in sorted(latest_by_worker.values(), key=lambda item: (item.clock_in, str(item.pk))):
            if str(entry.worker_id) not in seen:
                assignments.append((entry.worker, ''))
                seen.add(str(entry.worker_id))

        key = (str(shift.client_id), str(shift.location_id), shift.location.name)
        planned_start = shift.starts_at.astimezone(BERLIN)
        planned_end = shift.ends_at.astimezone(BERLIN)
        planned_minutes = max(0, int(
            (shift.ends_at.astimezone(dt_timezone.utc) -
             shift.starts_at.astimezone(dt_timezone.utc)).total_seconds() // 60
        ))
        for worker, slot_id in assignments:
            recorded = _rounded_recorded_interval(latest_by_worker.get(worker.pk))
            if recorded is not None:
                first, last, minutes = recorded
                source = 'IST'
            else:
                # Show PLAN exactly as entered; only IST gets outward rounding.
                first, last, minutes = planned_start, planned_end, planned_minutes
                source = 'PLAN'
            hotels[key].append({
                'datum': first.strftime('%d.%m.%Y'),
                'vorname': worker.user.first_name,
                'nachname': worker.user.last_name,
                'start': first.strftime('%H:%M'),
                'ende': last.strftime('%H:%M'),
                'stunden': decimal_hours(minutes),
                'bestaetigung': 'bestätigt',
                'minutes': minutes, 'source': source,
                'shift_id': str(shift.pk), 'slot_id': slot_id,
                'worker_id': str(worker.pk),
            })
    return {key: rows for key, rows in hotels.items() if rows}


def render_pdf(monday, group, hotels):
    output = BytesIO()
    c = canvas.Canvas(output, pagesize=(841.8898, 595.2756))
    c.setTitle(f'Stundenzettel - {GROUPS[group][0]} - KW{monday.isocalendar().week:02}')
    c.setAuthor('A+ Solution GmbH')
    page_number = 0
    source_rows_by_page = {}
    for key, rows in sorted(hotels.items(), key=lambda item: (item[0][2].casefold(), item[0][:2])):
        for offset in range(0, len(rows), 14):
            page_number += 1
            c.setFont('Helvetica-Bold', 10)
            c.setFillColorRGB(.72, .54, .08)
            c.acroForm.textfield(
                name=f'p{page_number}_bereich', value=GROUPS[group][1],
                x=167.24, y=514, width=180, height=18,
                fontName='Helvetica-Bold', fontSize=10, borderWidth=0,
                fillColor=colors.white, textColor=colors.HexColor('#B88A14'),
                forceBorder=False,
            )
            c.setFillColorRGB(0, 0, 0)
            c.setFont('Helvetica', 8)
            hotel_size = 8
            while c.stringWidth(key[2], 'Helvetica', hotel_size) > 285 and hotel_size > 5:
                hotel_size -= .25
            c.setFont('Helvetica', hotel_size)
            c.acroForm.textfield(
                name=f'p{page_number}_hotel', value=key[2], x=85, y=440,
                width=285, height=18, fontName='Helvetica',
                fontSize=hotel_size, borderWidth=0, fillColor=colors.white,
                textColor=colors.black, forceBorder=False,
            )
            c.setFont('Helvetica', 8)
            chunk = rows[offset:offset + 14]
            source_rows_by_page[page_number] = chunk
            for index in range(14):
                row = chunk[index] if index < len(chunk) else {}
                for field, (x, width) in zip(FIELDS, COLUMNS):
                    value = str(row.get(field, ''))
                    # Shrink long names to fit rather than clip or abbreviate them.
                    size = 8
                    while c.stringWidth(value, 'Helvetica', size) > width - 3 and size > 5:
                        size -= .25
                    c.acroForm.textfield(name=f'p{page_number}_{field}_{index+1:02}',
                        value=value, x=x, y=381.3543 - 24 * index, width=width, height=18.33,
                        fontName='Helvetica', fontSize=size, borderWidth=0,
                        fillColor=colors.white, textColor=colors.black, forceBorder=False)
            # Keep the original numeric-only footer, but make it editable.
            # Sum the displayed values to prevent misleading visible mismatches.
            y = 381.3543 - 24 * 14
            # Last numbered line: editable total and optional notes.
            for field, (x, width) in zip(FIELDS, COLUMNS):
                if field == 'stunden':
                    continue
                c.acroForm.textfield(name=f'p{page_number}_footer_{field}',
                    value='', x=x, y=y, width=width, height=18.33,
                    fontName='Helvetica', fontSize=8, borderWidth=0,
                    fillColor=colors.white, textColor=colors.black, forceBorder=False)
            c.acroForm.textfield(
                name=f'p{page_number}_gesamt', value=displayed_total(chunk),
                x=506.23, y=y, width=77.42, height=18.33,
                fontName='Helvetica', fontSize=8, borderWidth=0,
                fillColor=colors.white, textColor=colors.black,
                forceBorder=False, tooltip='Summe Stunden',
            )
            c.showPage()
    c.save()
    writer = PdfWriter()
    writer.clone_document_from_reader(PdfReader(output))
    background = PdfReader(TEMPLATE).pages[0]
    for page in writer.pages:
        page.merge_page(background, over=False)
    # Explicit left alignment and vertically centered single-line appearances.
    form = writer._root_object['/AcroForm']
    form[NameObject('/Q')] = NumberObject(0)
    # Adobe Acrobat/Reader performs on-blur updates when a time or hours
    # entry is edited. Browser PDF viewers may ignore PDF JavaScript, but all
    # fields (including the calculated total) remain editable everywhere.
    for page_index, page in enumerate(writer.pages, 1):
        widgets = {}
        for annot_ref in page.get('/Annots', []):
            widget = annot_ref.get_object()
            if widget.get('/Subtype') == '/Widget' and widget.get('/T'):
                widgets[str(widget['/T'])] = widget
                widget[NameObject('/Q')] = NumberObject(0)
                if widget.get('/V'):
                    appearance = widget['/AP']['/N']
                    height = float(appearance['/BBox'][3])
                    size = float(str(widget['/DA']).split()[1])
                    # Helvetica ascender and descender metrics.
                    baseline = (height - (0.718 - 0.207) * size) / 2
                    data = appearance.get_data()
                    data = re.sub(rb'1 0 0 1 [\d.]+ [\d.]+ Tm',
                                  f'1 0 0 1 2 {baseline:.4f} Tm'.encode('ascii'), data, count=1)
                    appearance.set_data(data)
        prefix = f'p{page_index}_'
        rows = [i for i in range(1, 15) if f'{prefix}stunden_{i:02}' in widgets]
        if not rows:
            continue
        total = f'{prefix}gesamt'
        update_total = (
            'var ids=' + repr([f'{prefix}stunden_{i:02}' for i in rows]).replace("'", '"') + ';'
            'var sum=0; for(var i=0;i<ids.length;i++){'
            'var f=this.getField(ids[i]);if(!f)continue;'
            'var s=String(f.value).replace(",",".").trim();'
            'if(s!=="" && isFinite(Number(s)))sum+=Number(s);}'
            'this.getField("' + total + '").value='
            'String(Math.round(sum*100)/100);'
        )
        for i in rows:
            suffix = f'{i:02}'
            hours_name = f'{prefix}stunden_{suffix}'
            start_name = f'{prefix}start_{suffix}'
            end_name = f'{prefix}ende_{suffix}'
            recalc = (
                'function m(t){var a=/^(\\d{1,2}):(\\d{2})$/.exec(String(t).trim());'
                'if(!a)return NaN;var h=Number(a[1]),n=Number(a[2]);'
                'return h<24&&n<60?h*60+n:NaN;}'
                'function fmt(t){t=((t%1440)+1440)%1440;'
                'return ("0"+Math.floor(t/60)).slice(-2)+":"'
                '+("0"+(t%60)).slice(-2);}'
                'var sf=this.getField("' + start_name + '");'
                'var ef=this.getField("' + end_name + '");'
                'var a=m(sf.value),b=m(ef.value);'
                'if(isFinite(a)&&isFinite(b)){'
                'var start=15*Math.floor(a/15),end=15*Math.ceil(b/15);'
                'sf.value=fmt(start);ef.value=fmt(end);'
                'var d=end-start;if(d<0)d+=1440;'
                'this.getField("' + hours_name + '").value='
                'String(Math.round(d/60*100)/100);}'
            )
            # When a shift spans a daylight-saving change or >=24 hours,
            # wall-clock start/end alone cannot reconstruct its true duration.
            # Preserve the initially correct UTC duration; operators can edit
            # Stunden directly, and that still updates the footer.
            source_rows = source_rows_by_page[page_index]
            row = source_rows[i - 1] if i <= len(source_rows) else {}
            if row.get('start') and row.get('ende'):
                start_h, start_m = map(int, row['start'].split(':'))
                end_h, end_m = map(int, row['ende'].split(':'))
                wall_minutes = (end_h * 60 + end_m - start_h * 60 - start_m) % 1440
                safe_clock_recalc = row['minutes'] == wall_minutes
            else:
                safe_clock_recalc = True
            for field in (start_name, end_name, hours_name):
                js = (recalc if field != hours_name and safe_clock_recalc else '') + update_total
                widgets[field][NameObject('/AA')] = DictionaryObject({
                    NameObject('/Bl'): DictionaryObject({
                        NameObject('/S'): NameObject('/JavaScript'),
                        NameObject('/JS'): TextStringObject(js),
                    })
                })
    result = BytesIO()
    writer.write(result)
    return result.getvalue()


@api_view(['GET'])
def export_stundenzettel(request):
    if not _manager_required(request):
        return JsonResponse({'detail': 'Keine Berechtigung.'}, status=403)
    try:
        monday = parse_week(str(request.query_params.get('week', '')))
    except ValueError:
        return JsonResponse({'detail': 'Bitte eine gültige Kalenderwoche wählen (JJJJ-Www).'}, status=400)
    group = request.query_params.get('group')
    if group not in GROUPS:
        return JsonResponse({'detail': 'Bitte Housekeeping oder Front Office wählen.'}, status=400)
    hotels = weekly_rows(monday, group)
    if not hotels:
        return JsonResponse({'detail': 'Keine geplanten Schichten für diesen Bereich in dieser Woche vorhanden.'}, status=404)
    response = HttpResponse(render_pdf(monday, group, hotels), content_type='application/pdf')
    iso = monday.isocalendar()
    response['Content-Disposition'] = f'attachment; filename="Stundenzettel - {GROUPS[group][0]} - KW{iso.week:02} - {iso.year}.pdf"'
    response['Cache-Control'] = 'private, no-store'
    return response
