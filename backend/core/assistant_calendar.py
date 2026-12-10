"""Deterministic Gregorian ranges for common reporting phrases."""
import calendar
import re
from datetime import date, datetime, timedelta

MONTHS = (
    ('januar', 'january', 'ژانویه'), ('februar', 'february', 'فوریه'),
    ('märz', 'maerz', 'march', 'مارس'), ('april', 'آوریل', 'اپریل'),
    ('mai', 'may', 'مه', 'می'), ('juni', 'june', 'ژوئن'),
    ('juli', 'july', 'ژوئیه', 'جولای'), ('august', 'اوت', 'آگوست'),
    ('september', 'سپتامبر'), ('oktober', 'october', 'اکتبر'),
    ('november', 'نوامبر'), ('dezember', 'december', 'دسامبر'),
)
WEEKDAYS = (
    ('montag', 'monday', 'دوشنبه'), ('dienstag', 'tuesday', 'سه‌شنبه', 'سه شنبه'),
    ('mittwoch', 'wednesday', 'چهارشنبه'), ('donnerstag', 'thursday', 'پنجشنبه', 'پنج‌شنبه'),
    ('freitag', 'friday', 'جمعه'), ('samstag', 'saturday', 'شنبه'),
    ('sonntag', 'sunday', 'یکشنبه', 'یک‌شنبه'),
)
DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك', '01234567890123456789یک')
MONTH_NUMBER = {word: index for index, words in enumerate(MONTHS, 1) for word in words}
MONTH_NAMES = '|'.join(sorted(MONTH_NUMBER, key=len, reverse=True))
EXPLICIT_DATE = r'(?:\d{4}-\d{2}-\d{2}|\d{1,2}\.\d{1,2}\.\d{4})'
SEPARATOR = r'(?:\bbis\b(?:\s+zum)?|\bto\b|\bthrough\b|\bتا\b|[–—])'
MONTH_RANGE = re.compile(rf'\b({MONTH_NAMES})\s+{SEPARATOR}\s+({MONTH_NAMES})\s+(\d{{4}})\b')
SINCE_MONTH = re.compile(rf'\b(?:seit|since|از)\s+({MONTH_NAMES})\b(?:\s+(\d{{4}})\b)?')
DATE_RANGE = re.compile(rf'(?<!\d)({EXPLICIT_DATE})\s*{SEPARATOR}\s*({EXPLICIT_DATE})(?!\d)')
SINCE_DATE = re.compile(rf'\b(?:seit|since|از)\s+({EXPLICIT_DATE})(?!\d)')
MONTH_ABBREVIATIONS = dict(zip(('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'), range(1, 13)))
MONTH_ABBREVIATIONS.update({'mär': 3, 'mrz': 3, 'okt': 10, 'dez': 12, 'sept': 9})
SINGLE_MONTHS = {**MONTH_NUMBER, **MONTH_ABBREVIATIONS}
SINGLE_MONTH = re.compile(r'\b(' + '|'.join(sorted(SINGLE_MONTHS, key=len, reverse=True)) + r')\.?\s+(\d{4})\b')


def parse_date(value):
    if '.' not in value:
        return date.fromisoformat(value)
    return datetime.strptime(value, '%d.%m.%Y').date()


def recognized_range(question, today):
    """Return dates for explicit ranges and unambiguous relative expressions."""
    text = question.casefold().translate(DIGITS)
    if match := DATE_RANGE.search(text):
        return tuple(parse_date(value) for value in match.groups())
    if match := MONTH_RANGE.search(text):
        first, last, year = match.groups()
        first, last, year = MONTH_NUMBER[first], MONTH_NUMBER[last], int(year)
        return date(year, first, 1), date(year, last, calendar.monthrange(year, last)[1])
    if match := SINCE_DATE.search(text):
        return parse_date(match[1]), today
    if match := SINCE_MONTH.search(text):
        # Leave phrases such as "since July or August" to clarification.
        if re.match(r'\s*(?:oder|or|یا|bis|to|تا)\b', text[match.end():]):
            return None
        month = MONTH_NUMBER[match[1]]
        year = int(match[2]) if match[2] else today.year - int(month > today.month)
        return date(year, month, 1), today
    if re.search(r'\b(?:letzten monat|letztem monat|last (?:calendar )?month|ماه (?:گذشته|قبل))\b', text):
        end = today.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end
    if re.search(r'\b(?:nächste woche|kommende woche|next week|هفته[ٔ‌ی ]* آینده)\b', text):
        start = today + timedelta(days=7 - today.weekday())
        return start, start + timedelta(days=6)
    for weekday, (de, en, *fa) in enumerate(WEEKDAYS):
        names = '|'.join(fa)
        if re.search(rf'\b(?:(?:nächsten|kommenden) {de}|next {en}|(?:{names})[ٔ‌ی ]* آینده)\b', text):
            result = today + timedelta(days=(weekday - today.weekday()) % 7 or 7)
            return result, result
    months = list(SINGLE_MONTH.finditer(text))
    if len(months) == 1:
        match = months[0]
        # Do not override provider interpretation of an explicit comparison or range.
        if not re.search(r'\b(?:since|seit|from|von|bis|to|through|oder|or|and|und|versus|vs|از|تا|یا)\b|[–—]', text):
            month, year = SINGLE_MONTHS[match[1]], int(match[2])
            return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
    return None
