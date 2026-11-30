export type Language = 'de' | 'en' | 'fa';
export type Row = Record<string, string | number | boolean | null>;
export type Plan = { language?: Language; tool?: string; start?: string; end?: string; role?: string;
  approval?: string; group?: string; employees?: string[]; customer?: string; event?: string; schedule_status?: string;
  export?: 'pdf' | 'xlsx' | 'csv' | ''; };
export type Result = { status: string; source?: string; totals?: Row[]; warnings?: Record<string, number>;
  preview?: Row[]; row_count?: number; total_count?: number; freshness?: string; as_of?: string; query?: string;
  choices?: { name: string; code: string }[] };
export type Turn = { id: string; question: string; state: string; result: Result; plan: Plan; created_at?: string };

const labels: Record<string, [string, string, string]> = {
  date: ['Datum', 'Date', 'تاریخ'], period: ['Zeitraum', 'Period', 'بازه'],
  name: ['Name', 'Name', 'نام'], start: ['Beginn', 'Start', 'شروع'], end: ['Ende', 'End', 'پایان'],
  customer: ['Kunde', 'Customer', 'مشتری'], event: ['Veranstaltung', 'Event', 'رویداد'],
  role: ['Funktion', 'Role', 'نقش'], source: ['Nachweis', 'Evidence', 'مدرک'],
  status: ['Schichtstatus', 'Shift status', 'وضعیت شیفت'], assignment: ['Besetzung', 'Assignment', 'تخصیص'],
  entry_approved: ['Freigegeben', 'Approved', 'تأیید شده'],
  change: ['Änderung', 'Change', 'تغییر'], change_time: ['Protokolliert am', 'Logged at', 'زمان ثبت'],
  change_count: ['Protokollierte Änderungen', 'Logged changes', 'تغییرات ثبت‌شده'],
  balance_open: ['Monat offen', 'Month open', 'ماه باز'], target_verified: ['Sollwert belegt', 'Target supported by records', 'ساعات هدف مستند'],
  record_type: ['Datentyp', 'Record type', 'نوع رکورد'], break_source: ['Pausenquelle', 'Break source', 'منبع استراحت'],
  gross_minutes: ['Bruttozeit', 'Gross time', 'زمان ناخالص'], break_minutes: ['Pause', 'Break', 'استراحت'],
  net_minutes: ['Nettozeit', 'Net time', 'زمان خالص'], average_minutes: ['Ø Netto/Tag', 'Avg. net/day', 'میانگین خالص روزانه'],
  worked_shifts: ['Geleistete Schichten', 'Worked shifts', 'شیفت انجام‌شده'],
  working_days: ['Arbeitstage', 'Distinct working days', 'روز کاری مجزا'],
  entries: ['Zeiteinträge', 'Time entries', 'رکورد زمانی'],
  unlinked_entries: ['Ohne Schichtbezug', 'Unlinked entries', 'رکورد بدون شیفت'],
  historical_entries: ['Historische Nachweise', 'Historical records', 'رکورد تاریخی'],
  pending_entries_included: ['Offene Nachweise', 'Pending records included', 'رکورد در انتظار تأیید'],
  employment_date: ['Eintrittsdatum', 'Employment start', 'آغاز استخدام'],
  employment_date_verified: ['Eintritt geprüft', 'Employment start verified', 'تاریخ استخدام تأیید شده'],
  first_working_day: ['Erster erfasster Arbeitstag', 'First recorded working day', 'اولین روز کاری ثبت‌شده'],
  actual_hours: ['Ist (Std.)', 'Actual (h)', 'واقعی (ساعت)'], target_hours: ['Soll (Std.)', 'Target (h)', 'هدف (ساعت)'],
  difference_hours: ['Differenz (Std.)', 'Difference (h)', 'اختلاف (ساعت)'], balance_hours: ['Saldo (Std.)', 'Balance (h)', 'مانده (ساعت)'],
  scheduled_slots: ['Geplante Stellen', 'Scheduled slots', 'جایگاه برنامه‌ریزی‌شده'],
  open_slots: ['Offene Stellen', 'Open slots', 'جایگاه باز'], unassigned_slots: ['Unbesetzte Stellen', 'Unassigned slots', 'جایگاه بدون تخصیص'],
  planned_minutes: ['Geplante Nettozeit', 'Planned net time', 'زمان خالص برنامه'],
  actual_minutes: ['Erfasste Nettozeit', 'Recorded net time', 'زمان خالص ثبت‌شده'],
  employees_without_shift: ['Mitarbeiter ohne Schicht', 'Employees without a shift', 'کارمند بدون شیفت'],
  approved: ['Freigegeben', 'Approved', 'تأییدشده'], historical: ['Historischer Import', 'Historical import', 'داده تاریخی واردشده'],
  pending: ['Offen', 'Pending', 'در انتظار'], verified: ['Freigegeben + historischer Import', 'Approved + historical imports', 'تأییدشده و داده تاریخی'],
  all: ['Alle', 'All', 'همه'], cancelled: ['Storniert', 'Cancelled', 'لغوشده'], completed: ['Abgeschlossen', 'Completed', 'انجام‌شده'],
  draft: ['Entwurf', 'Draft', 'پیش‌نویس'], published: ['Veröffentlicht', 'Published', 'منتشرشده'], confirmed: ['Bestätigt', 'Confirmed', 'تأییدشده'],
  claimed: ['Besetzt', 'Assigned', 'تخصیص‌یافته'], open: ['Offen', 'Open', 'باز'], unassigned: ['Unbesetzt', 'Unassigned', 'بدون تخصیص'],
  planned: ['Dienstplan', 'Planned', 'برنامه'], actual: ['Zeiterfassung', 'Actual', 'ثبت واقعی'],
  entry: ['Zeiteintrag', 'Time entry', 'رکورد زمانی'], missing: ['Fehlt', 'Missing', 'ناموجود'],
};
export const order = Object.keys(labels).slice(0, Object.keys(labels).indexOf('approved'));

const warnings: Record<string, [string, string, string]> = {
  pending: ['Offene Zeiteinträge ausgeschlossen', 'Pending entries excluded', 'رکوردهای تأییدنشده حذف شدند'],
  incomplete: ['Unvollständige Zeiteinträge ausgeschlossen', 'Incomplete entries excluded', 'رکوردهای ناقص حذف شدند'],
  cancelled_link: ['Zeiteinträge mit stornierter Schicht ausgeschlossen', 'Entries linked to cancelled shifts excluded', 'رکوردهای مرتبط با شیفت لغوشده حذف شدند'],
  invalid_duration: ['Ungültige Zeit- oder Pausenangaben ausgeschlossen', 'Invalid durations excluded', 'مدت یا استراحت نامعتبر حذف شد'],
  overlaps: ['Überlappende Zeiteinträge in den Summen. Dauer kann doppelt erfasst sein.', 'Overlapping entries are included. Durations may be double-counted.', 'هم‌پوشانی رکوردها ممکن است باعث دوباره‌شماری مدت شود.'],
  missing_break: ['Pausenangabe fehlt. Nettozeit kann zu hoch sein.', 'Missing breaks. Net time may be overstated.', 'استراحت ثبت نشده و زمان خالص ممکن است بیش‌برآورد شود.'],
  planned_break: ['Pause aus dem Dienstplan übernommen', 'Break taken from the schedule', 'استراحت از برنامه شیفت گرفته شده است'],
  missing_shift: ['Schicht zum Audit-Eintrag nicht mehr vorhanden', 'Shift for this audit entry is unavailable', 'شیفت مرتبط با رکورد تغییر موجود نیست'],
  missing_customer: ['Zeiteinträge ohne Kundenbezug ausgeschlossen', 'Entries without a linked customer excluded', 'رکوردهای بدون مشتری حذف شدند'],
  unlinked_entries: ['Einträge ohne Veranstaltungsnummer', 'Entries without an event number', 'رکورد بدون شماره رویداد'],
};

export function tr(lang: Language, de: string, en: string, fa: string) {
  return lang === 'fa' ? fa : lang === 'en' ? en : de;
}

export function label(key: string, lang: Language) {
  return labels[key] ? tr(lang, ...labels[key]) : key;
}

export function warning(key: string, lang: Language) {
  return warnings[key] ? tr(lang, ...warnings[key]) : key;
}

const locale = { de: 'de-DE', en: 'en-GB', fa: 'fa-IR-u-ca-gregory' };
const berlin = 'Europe/Berlin';
export function dateLabel(value: string, lang: Language) {
  if (/^\d{4}-\d{2}$/.test(value)) return new Intl.DateTimeFormat(locale[lang], {
    month: 'long', year: 'numeric', timeZone: berlin,
  }).format(new Date(value + '-01T12:00:00Z'));
  return new Intl.DateTimeFormat(locale[lang], { dateStyle: 'medium', timeZone: berlin }).format(new Date(value));
}

export function instantLabel(value: string, lang: Language) {
  return new Intl.DateTimeFormat(locale[lang], { dateStyle: 'short', timeStyle: 'short', timeZone: berlin }).format(new Date(value));
}

export function cellLabel(key: string, value: Row[string] | undefined, lang: Language): string {
  const number = new Intl.NumberFormat(locale[lang]);
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'boolean') return value ? tr(lang, 'Ja', 'Yes', 'بله') : tr(lang, 'Nein', 'No', 'خیر');
  if (typeof value === 'number' && key.endsWith('_minutes')) {
    return `${number.format(Math.floor(value / 60))} h ${number.format(value % 60)} min`;
  }
  if (typeof value === 'number') return number.format(value);
  if (key.endsWith('_hours') && Number.isFinite(Number(value))) return number.format(Number(value));
  if (/^\d{4}-\d\d(-\d\d)?$/.test(value)) return dateLabel(value, lang);
  if (/^\d{4}-\d\d-\d\dT/.test(value)) return instantLabel(value, lang);
  if (['source', 'status', 'assignment', 'record_type', 'break_source'].includes(key)) return label(value, lang);
  return value;
}

export function contextLabel(plan: Plan): string {
  const lang = plan.language || 'de';
  const from = plan.start ? dateLabel(plan.start, lang) : tr(lang, 'Beginn der Aufzeichnung', 'Start of records', 'آغاز رکوردها');
  const to = plan.end ? dateLabel(plan.end, lang) : tr(lang, 'Ohne Endgrenze', 'No end date', 'بدون تاریخ پایان');
  const filters = [...(plan.employees ?? []), plan.customer, plan.event, plan.role,
    plan.approval && label(plan.approval, lang), plan.schedule_status && label(plan.schedule_status, lang)].filter(Boolean);
  return [from === to ? from : `${from} – ${to}`, ...filters, 'Europe/Berlin'].join(' · ');
}

export function message(turn: Turn) {
  const lang = turn.plan.language || (/[؀-ۿ]/.test(turn.question) ? 'fa' : 'de');
  const result = turn.result;
  if (turn.state === 'cancelled') return tr(lang, 'Antwort gestoppt.', 'Response stopped.', 'پاسخ متوقف شد.');
  if (result.status === 'ok') {
    const titles: Record<string, [string, string, string]> = {
      employee_work: ['Erfasste Arbeitszeit', 'Recorded working time', 'زمان کار ثبت‌شده'],
      employee_dates: ['Eintritt und erster Arbeitstag', 'Employment start and first recorded work', 'استخدام و اولین روز ثبت‌شده'],
      employee_balances: ['Erfasste Arbeitszeitkonten', 'Recorded working-time balances', 'مانده حساب ساعات کار'],
      customer_work: ['Erfasste Einsatzzeit nach Kunde', 'Recorded work by customer', 'زمان کار ثبت‌شده به تفکیک مشتری'],
      event_work: ['Erfasste Einsatzzeit nach Veranstaltung', 'Recorded work by event', 'زمان کار ثبت‌شده به تفکیک رویداد'],
      changed_shifts: ['Protokollierte Dienstplanänderungen', 'Logged schedule changes', 'تغییرات ثبت‌شده برنامه شیفت'],
      schedule: ['Dienstplan', 'Schedule', 'برنامه شیفت'],
      open_shifts: ['Offene Stellen im Dienstplan', 'Open slots in the schedule', 'جایگاه‌های باز در برنامه'],
      employees_without_shift: ['Aktive Mitarbeiter ohne zugeteilte Schicht', 'Active employees without an assigned shift', 'کارکنان فعال بدون شیفت تخصیص‌یافته'],
      planned_actual: ['Plan- und Ist-Zeiten', 'Planned and recorded time', 'ساعات برنامه و ساعات ثبت‌شده'],
    };
    return tr(lang, ...(titles[turn.plan.tool ?? ''] ?? ['Bericht', 'Report', 'گزارش']));
  }
  if (result.status === 'ambiguous') return tr(lang, 'Welche Person oder Firma meinen Sie?', 'Which person or company did you mean?', 'منظور شما کدام فرد یا شرکت است؟');
  if (result.status === 'not_found') return tr(lang, 'Kein passender Name gefunden. Bitte vollständigen Namen oder Nummer angeben.', 'No matching name. Enter a full name or number.', 'نامی پیدا نشد. نام کامل یا شماره را وارد کنید.');
  if (result.status === 'clarify') return tr(lang, 'Bitte konkretisieren Sie den Bericht, die Person oder den Zeitraum.', 'Specify the report, employee or date range.', 'نوع گزارش، کارمند یا بازه زمانی را مشخص کنید.');
  if (result.status === 'unsupported') return tr(lang, 'Diese Anfrage wird vom KI-Assistenten nicht unterstützt.', 'The assistant does not support this request.', 'دستیار از این درخواست پشتیبانی نمی‌کند.');
  if (result.status === 'limit') return tr(lang, 'Der Bericht ist zu groß. Bitte Zeitraum oder Auswahl eingrenzen.', 'The report is too large. Narrow the date range or selection.', 'گزارش بیش از حد بزرگ است. بازه یا انتخاب را محدود کنید.');
  return tr(lang, 'Die Antwort konnte nicht erstellt werden. Bitte erneut versuchen.', 'The response could not be prepared. Try again.', 'پاسخ آماده نشد. دوباره تلاش کنید.');
}
