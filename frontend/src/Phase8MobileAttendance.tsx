import React, { useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { IonIcon } from '@ionic/react';
import {
  addOutline,
  briefcaseOutline,
  calendarOutline,
  chevronBackOutline,
  createOutline,
  informationCircleOutline,
  documentTextOutline,
  locationOutline,
  personOutline,
  timeOutline,
  trashOutline,
} from 'ionicons/icons';
import { api, apiBlob } from './api';
import { saveSchedulePdf } from './saveSchedulePdf';
import ScheduleDatePicker from './ScheduleDatePicker';
import './phase8-mobile-attendance-flow.css';

const TZ = 'Europe/Berlin';
// Intl constructors are expensive on mobile WebViews. Reuse the same instances.
const monthFormatter = new Intl.DateTimeFormat('de-DE', { month: 'long', timeZone: TZ });
const shortMonthFormatter = new Intl.DateTimeFormat('de-DE', { month: 'short', timeZone: TZ });
const dateFormatter = new Intl.DateTimeFormat('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric', timeZone: TZ });
const dayFormatter = new Intl.DateTimeFormat('de-DE', { weekday: 'short', day: '2-digit', month: 'short', timeZone: TZ });
const timeFormatter = new Intl.DateTimeFormat('de-DE', { hour: '2-digit', minute: '2-digit', timeZone: TZ });
const dayKeyFormatter = new Intl.DateTimeFormat('en-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit' });
const hoursFormatter = new Intl.NumberFormat('de-DE', { minimumFractionDigits: 1, maximumFractionDigits: 2 });
const fmtMonth = (date: Date) => monthFormatter.format(date);
const fmtMonthShort = (date: Date) => shortMonthFormatter.format(date).replace('.', '');
const fmtDate = (value: string) => dateFormatter.format(new Date(value));
const fmtDay = (value: string) => dayFormatter.format(new Date(value));
const fmtTime = (value: string) => timeFormatter.format(new Date(value));
function reportDateLabel(value: string) {
  const [year, month, day] = String(value || '').split('-').map(Number);
  if (!year || !month || !day) return value || '–';
  return new Intl.DateTimeFormat('de-DE', {
    timeZone: 'UTC',
    weekday: 'short',
    day: '2-digit',
    month: 'short',
    year: 'numeric',
  }).format(new Date(Date.UTC(year, month - 1, day, 12)));
}

function firstOfMonth(date: Date) { const [year, month] = dayKey(date.toISOString()).split('-').map(Number); return new Date(Date.UTC(year, month - 1, 1, 12)); }
function monthStart(offset: number, from = firstOfMonth(new Date())) { return new Date(Date.UTC(from.getUTCFullYear(), from.getUTCMonth() + offset, 1, 12)); }
function key(date: Date) { return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, '0')}`; }
function lastOfMonth(end: Date) { return new Date(Date.UTC(end.getUTCFullYear(), end.getUTCMonth(), 0, 12)); }
function label(start: Date, end: Date) { const last = lastOfMonth(end); return `1. ${fmtMonth(start)} – ${last.getUTCDate()}. ${fmtMonth(last)} ${last.getUTCFullYear()}`; }
function shortLabel(start: Date, end: Date) { const last = lastOfMonth(end); return `${start.getUTCDate()}. ${fmtMonthShort(start)} – ${last.getUTCDate()}. ${fmtMonthShort(last)} ${last.getUTCFullYear()}`; }
function monthDistance(newer: Date, older: Date) { return (newer.getUTCFullYear() - older.getUTCFullYear()) * 12 + (newer.getUTCMonth() - older.getUTCMonth()); }
function entryMinutes(entry: any) {
  if (Number.isFinite(Number(entry?.worked_minutes))) return Math.max(0, Number(entry.worked_minutes));
  if (!entry?.clock_in || !entry?.clock_out) return 0;
  return Math.max(0, Math.round((new Date(entry.clock_out).getTime() - new Date(entry.clock_in).getTime()) / 60000));
}
function hoursNumber(minutes: number) { return (minutes / 60).toFixed(2); }
function workerId(entry: any) { return String(entry?.worker || ''); }
function workerName(entry: any) { return String(entry?.worker_name || 'Mitarbeiter'); }
function initials(name: string) { return name.trim().split(/\s+/).slice(0, 2).map((part) => part[0] || '').join('').toUpperCase() || 'MA'; }
function inputDateTime(value?: string) {
  if (!value) return '';
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: TZ,
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }).formatToParts(new Date(value));
  const part = (type: Intl.DateTimeFormatPartTypes) => parts.find((item) => item.type === type)?.value || '';
  return `${part('year')}-${part('month')}-${part('day')}T${part('hour')}:${part('minute')}`;
}
function addInputMinutes(value: string, minutes: number) {
  const match = value.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/);
  if (!match) return value;
  const date = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]), Number(match[4]), Number(match[5]) + minutes));
  return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, '0')}-${String(date.getUTCDate()).padStart(2, '0')}T${String(date.getUTCHours()).padStart(2, '0')}:${String(date.getUTCMinutes()).padStart(2, '0')}`;
}
function defaultInput(period?: { start: Date; end: Date }) {
  const now = new Date();
  if (period && attendanceMonthKey(now.toISOString()) !== key(period.start)) return `${key(period.start)}-01T10:00`;
  const candidate = now;
  const rounded = new Date(candidate);
  rounded.setMinutes(Math.floor(rounded.getMinutes() / 15) * 15, 0, 0);
  return inputDateTime(rounded.toISOString());
}
function dayKey(value: string) {
  const parts = dayKeyFormatter.formatToParts(new Date(value));
  const values = Object.fromEntries(parts.filter((part) => part.type !== 'literal').map((part) => [part.type, part.value]));
  return `${values.year}-${values.month}-${values.day}`;
}
export function attendanceMonthKey(value?: string) {
  if (!value || Number.isNaN(new Date(value).getTime())) return '';
  return dayKey(value).slice(0, 7);
}
type AttendanceMonth = { entries: any[]; minutes: number; workers: Set<string> };
const EMPTY_ENTRIES: any[] = [];
// One pass through history, rather than one scan per month on every render.
export function indexAttendanceHistory(history: any[]) {
  const months = new Map<string, AttendanceMonth>();
  let earliest = '';
  for (const entry of history) {
    const month = attendanceMonthKey(entry?.clock_in);
    if (!month) continue;
    if (!earliest || month < earliest) earliest = month;
    let bucket = months.get(month);
    if (!bucket) {
      bucket = { entries: [], minutes: 0, workers: new Set<string>() };
      months.set(month, bucket);
    }
    bucket.entries.push(entry);
    bucket.minutes += entryMinutes(entry);
    if (entry?.worker) bucket.workers.add(workerId(entry));
  }
  return { months, earliest };
}
function unpack(payload: any) { return Array.isArray(payload) ? payload : payload?.results || []; }

async function fetchWorkers() {
  const rows: any[] = [];
  for (let page = 1; page <= 20; page += 1) {
    const payload: any = await api(`workers/?ordering=user__last_name&page=${page}`);
    rows.push(...unpack(payload));
    if (Array.isArray(payload) || !payload?.next) break;
  }
  return rows;
}

type EditForm = {
  mode: 'create' | 'edit';
  id?: string;
  worker: string;
  clock_in: string;
  clock_out: string;
  break_minutes: number;
  edit_reason: string;
};

function Phase8MobileAttendance({ data, showWorker = false, isAdmin = false }: { data: any; showWorker?: boolean; isAdmin?: boolean }) {
  const [history, setHistory] = useState<any[]>(() => Array.isArray(data.history) ? data.history : []);
  const [workers, setWorkers] = useState<any[]>([]);
  const [selected, setSelected] = useState<string>();
  const [selectedWorker, setSelectedWorker] = useState<string>();
  const [selectedEntry, setSelectedEntry] = useState<any>();
  const [shiftDetail, setShiftDetail] = useState<any>();
  const [form, setForm] = useState<EditForm>();
  const [historyOpen, setHistoryOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [pendingApprovals, setPendingApprovals] = useState<any[]>(() => Array.isArray(data.unapproved_entries) ? data.unapproved_entries : []);
  const [approval, setApproval] = useState<any>();
  const [reportOpen, setReportOpen] = useState(false);
  const [reportBusy, setReportBusy] = useState(false);
  const [reportError, setReportError] = useState('');
  const [reportClients, setReportClients] = useState<any[]>([]);
  const [reportLocations, setReportLocations] = useState<any[]>([]);
  const [reportMode, setReportMode] = useState<'summary' | 'details'>('summary');
  const [reportDateField, setReportDateField] = useState<'date_from' | 'date_to' | ''>('');
  const [report, setReport] = useState<any>(() => {
    const today = new Intl.DateTimeFormat('en-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date());
    return { date_from: today.slice(0, 8) + '01', date_to: today, workers: [], groups: [], clients: [], locations: [], approval: 'all' };
  });

  useEffect(() => {
    document.body.classList.add('wiw-attendance-active');
    return () => {
      document.body.classList.remove('wiw-attendance-active');
      document.body.classList.remove('wiw-attendance-drilldown');
    };
  }, []);

  useEffect(() => {
    setHistory(Array.isArray(data.history) ? data.history : EMPTY_ENTRIES);
  }, [data.history]);

  useEffect(() => {
    setPendingApprovals(Array.isArray(data.unapproved_entries) ? data.unapproved_entries : []);
  }, [data.unapproved_entries]);

  useEffect(() => {
    if (!showWorker) return;
    let cancelled = false;
    void Promise.all([
      fetchWorkers(),
      api('clients/?ordering=name'),
      api('locations/'),
    ]).then(([rows, clientPayload, locationPayload]) => {
      if (cancelled) return;
      setWorkers(rows);
      setReportClients(unpack(clientPayload).filter((client: any) => client.active !== false));
      setReportLocations(unpack(locationPayload).filter((location: any) => location.active !== false));
    }).catch(() => undefined);
    return () => { cancelled = true; };
  }, [showWorker]);

  useEffect(() => {
    document.body.classList.toggle('wiw-attendance-drilldown', Boolean(selected));
    return () => document.body.classList.remove('wiw-attendance-drilldown');
  }, [selected]);

  useEffect(() => {
    setShiftDetail(undefined);
    setHistoryOpen(false);
    if (!selectedEntry?.shift) return;
    let cancelled = false;
    void api(`shifts/${selectedEntry.shift}/`).then((detail) => { if (!cancelled) setShiftDetail(detail); }).catch(() => undefined);
    return () => { cancelled = true; };
  }, [selectedEntry?.id]);

  const workerMap = useMemo(() => new Map(workers.map((worker: any) => [String(worker.id), worker])), [workers]);
  const historyIndex = useMemo(() => indexAttendanceHistory(history), [history]);
  const periods = useMemo(() => {
    const current=firstOfMonth(new Date());
    const earliest=historyIndex.earliest ? new Date(historyIndex.earliest + '-01T12:00:00Z') : monthStart(-12, current);
    const count=Math.max(1, monthDistance(current, earliest) + 1);
    return Array.from({length:count},(_, index) => {
      const start=monthStart(-index, current), end=monthStart(1 - index, current);
      return { key: key(start), start, end, label: label(start, end) };
    });
  }, [historyIndex]);
  const period = periods.find((item) => item.key === selected);
  const periodEntries = period ? historyIndex.months.get(period.key)?.entries || EMPTY_ENTRIES : EMPTY_ENTRIES;
  const periodWorkers = useMemo(() => {
    const grouped = new Map<string, { id: string; name: string; entries: any[] }>();
    for (const entry of periodEntries) {
      const id = workerId(entry);
      if (!grouped.has(id)) grouped.set(id, { id, name: workerName(entry), entries: [] });
      grouped.get(id)!.entries.push(entry);
    }
    return Array.from(grouped.values()).sort((a, b) => a.name.localeCompare(b.name, 'de'));
  }, [periodEntries]);
  const currentWorker = periodWorkers.find((item) => item.id === selectedWorker);
  const workerEntries = useMemo(() => {
    const source = showWorker ? currentWorker?.entries || EMPTY_ENTRIES : periodEntries;
    return [...source].sort((a: any, b: any) => new Date(a.clock_in).getTime() - new Date(b.clock_in).getTime());
  }, [periodEntries, currentWorker, showWorker]);
  const workerMinutes = useMemo(() => workerEntries.reduce((sum: number, entry: any) => sum + entryMinutes(entry), 0), [workerEntries]);
  const groupedDays = useMemo(() => {
    const groups = new Map<string, any[]>();
    for (const entry of workerEntries) {
      const day = dayKey(entry.clock_in);
      if (!groups.has(day)) groups.set(day, []);
      groups.get(day)!.push(entry);
    }
    return Array.from(groups.entries());
  }, [workerEntries]);

  function openApproval(entry: any) {
    setApproval({
      entry,
      clock_in: inputDateTime(entry.clock_in),
      clock_out: inputDateTime(entry.clock_out),
      break_minutes: Number(entry.effective_break_minutes ?? entry.break_minutes ?? 0),
      reason: '',
    });
    setMessage('');
  }

  async function approveEntry() {
    if (!approval?.entry?.id) return;
    setBusy(true);
    setMessage('');
    try {
      await api(`time-entries/${approval.entry.id}/approve/`, {
        method: 'POST',
        body: JSON.stringify({
          clock_in: approval.clock_in,
          clock_out: approval.clock_out,
          break_minutes: Number(approval.break_minutes || 0),
          reason: String(approval.reason || '').trim(),
        }),
      });
      const approvedId = String(approval.entry.id);
      setApproval(undefined);
      setPendingApprovals((current) => current.filter((entry) => String(entry.id) !== approvedId));
      await refreshHistory();
    } catch (error: any) {
      setMessage(error?.message || 'Zeiteintrag konnte nicht freigegeben werden.');
    } finally {
      setBusy(false);
    }
  }

  async function downloadAttendanceReport() {
    if (reportBusy) return;
    if (!report.date_from || !report.date_to || report.date_from > report.date_to) {
      setReportError('Bitte einen gültigen Zeitraum auswählen.');
      return;
    }
    setReportBusy(true);
    setReportError('');
    try {
      const params = new URLSearchParams({ date_from: report.date_from, date_to: report.date_to });
      if (report.workers?.length) params.set('workers', report.workers.join(','));
      if (report.groups?.length) params.set('groups', report.groups.join(','));
      if (reportMode === 'details') {
        if (report.clients?.length) params.set('clients', report.clients.join(','));
        if (report.locations?.length) params.set('locations', report.locations.join(','));
        params.set('approval', report.approval || 'all');
      }
      const endpoint = reportMode === 'details' ? 'reports/attendance-details.pdf' : 'reports/attendance.pdf';
      const result = await apiBlob(`${endpoint}?${params.toString()}`);
      await saveSchedulePdf(result.blob, result.filename, reportMode === 'details' ? 'Zeiteinträge' : 'Arbeitszeitbericht');
      setReportOpen(false);
    } catch (error: any) {
      setReportError(error?.message || 'Arbeitszeit PDF konnte nicht erstellt werden.');
    } finally {
      setReportBusy(false);
    }
  }

  async function refreshHistory() {
    const payload: any = await api('attendance/history/');
    setHistory(Array.isArray(payload?.history) ? payload.history : []);
  }

  function openCreate(worker = '') {
    if (!showWorker) return;
    const start = defaultInput(period);
    setForm({ mode: 'create', worker, clock_in: start, clock_out: addInputMinutes(start, 240), break_minutes: 0, edit_reason: '' });
    setMessage('');
  }

  function openEdit(entry: any) {
    if (!showWorker) return;
    setForm({
      mode: 'edit', id: String(entry.id), worker: workerId(entry), clock_in: inputDateTime(entry.clock_in), clock_out: inputDateTime(entry.clock_out), break_minutes: Number(entry.effective_break_minutes ?? entry.break_minutes ?? 0), edit_reason: entry.edit_reason || '',
    });
    setMessage('');
  }

  async function saveForm() {
    if (!form || !showWorker) return;
    if (!form.worker || !form.clock_in || !form.clock_out) { setMessage('Bitte Mitarbeiter, Beginn und Ende vollständig ausfüllen.'); return; }
    if (new Date(form.clock_out).getTime() <= new Date(form.clock_in).getTime()) { setMessage('Das Ende muss nach dem Beginn liegen.'); return; }
    if (form.mode === 'edit' && form.edit_reason.trim().length < 3) { setMessage('Bitte einen kurzen Änderungsgrund angeben.'); return; }
    setBusy(true);
    try {
      const body: any = { worker: form.worker, clock_in: form.clock_in, clock_out: form.clock_out, break_minutes: Number(form.break_minutes || 0) };
      if (form.mode === 'edit') body.edit_reason = form.edit_reason.trim();
      const saved: any = await api(form.mode === 'edit' ? `time-entries/${form.id}/` : 'time-entries/', {
        method: form.mode === 'edit' ? 'PATCH' : 'POST', body: JSON.stringify(body),
      });
      await refreshHistory();
      setForm(undefined);
      setMessage('');
      if (form.mode === 'create') {
        setSelectedWorker(String(saved.worker || form.worker));
      } else {
        setSelectedEntry(saved);
      }
    } catch (error: any) {
      setMessage(error?.message || 'Zeiteintrag konnte nicht gespeichert werden.');
    } finally {
      setBusy(false);
    }
  }

  async function removeEntry(entry: any) {
    if (!showWorker || !entry?.id) return;
    if (!window.confirm('Diesen Zeiteintrag wirklich löschen?')) return;
    setBusy(true);
    try {
      await api(`time-entries/${entry.id}/`, { method: 'DELETE' });
      await refreshHistory();
      setSelectedEntry(undefined);
      setMessage('');
    } catch (error: any) {
      setMessage(error?.message || 'Zeiteintrag konnte nicht gelöscht werden.');
    } finally {
      setBusy(false);
    }
  }

  if (approval && showWorker) {
    return <div className="wiw-attendance-editor" data-testid="phase8-attendance-approval">
      <div className="wiw-attendance-toolbar">
        <button type="button" className="back" aria-label="Zurück" onClick={() => setApproval(undefined)}><IonIcon icon={chevronBackOutline} /></button>
        <strong>Arbeitszeit prüfen</strong>
        <button type="button" className="text-action" disabled={busy} onClick={() => void approveEntry()}>{busy ? '…' : 'Freigeben'}</button>
      </div>
      <div className="wiw-edit-form">
        <div className="wiw-approval-person"><b>{approval.entry.worker_name}</b><small>{approval.entry.shift_title || 'Arbeitszeit'}</small></div>
        <label><span>Beginn</span><input type="datetime-local" value={approval.clock_in} onChange={(event) => setApproval({ ...approval, clock_in: event.target.value })} /></label>
        <label><span>Ende</span><input type="datetime-local" value={approval.clock_out} onChange={(event) => setApproval({ ...approval, clock_out: event.target.value })} /></label>
        <div className="wiw-mobile-pause-editor">
          <span>Pause</span>
          <div><button type="button" onClick={() => setApproval({ ...approval, break_minutes: Math.max(0, Number(approval.break_minutes || 0) - 5) })}>−</button><b>{Number(approval.break_minutes || 0)} Min.</b><button type="button" onClick={() => setApproval({ ...approval, break_minutes: Number(approval.break_minutes || 0) + 5 })}>+</button></div>
        </div>
        <label><span>Prüfhinweis (optional)</span><textarea rows={3} value={approval.reason} onChange={(event) => setApproval({ ...approval, reason: event.target.value })} /></label>
        {message && <div className="wiw-attendance-message">{message}</div>}
      </div>
    </div>;
  }

  if (reportOpen && showWorker) {
    const activeWorkers = workers.filter((worker: any) => worker.active !== false && !String(worker?.user_detail?.email || '').endsWith('@sync.invalid'));
    const groups = [
      { value: 'service', label: 'Service' },
      { value: 'housekeeping', label: 'Housekeeping' },
      { value: 'front_office', label: 'Front Office' },
    ];
    const detailReport = reportMode === 'details';
    const selectedClientIds = new Set((report.clients || []).map(String));
    const visibleLocations = reportLocations.filter((location: any) => !selectedClientIds.size || selectedClientIds.has(String(location.client || '')));
    return createPortal(<div className="attendance-pdf-screen" data-testid="phase8-attendance-report">
      <section className="wiw-pdf-sheet attendance-pdf-sheet">
        <header className="attendance-pdf-topbar">
          <button type="button" className="attendance-pdf-back" disabled={reportBusy} onClick={() => setReportOpen(false)}>‹ Zurück</button>
          <div><b>{detailReport ? 'Zeiteinträge als PDF' : 'Arbeitszeit als PDF'}</b><small>{detailReport ? 'Einzelne erfasste Zeiten exportieren' : 'Summen nach Mitarbeiter exportieren'}</small></div>
          <button type="button" className="attendance-pdf-finish" disabled={reportBusy} onClick={() => void downloadAttendanceReport()}>{reportBusy ? '…' : 'Fertig'}</button>
        </header>
          <div className="wiw-pdf-scroll">
            <div className="wiw-pdf-dates">
              <label>Von<button type="button" aria-label="PDF Startdatum" onClick={() => setReportDateField('date_from')}>{reportDateLabel(report.date_from)}</button></label>
              <label>Bis<button type="button" aria-label="PDF Enddatum" onClick={() => setReportDateField('date_to')}>{reportDateLabel(report.date_to)}</button></label>
            </div>

            <div className="wiw-pdf-filter-block">
              <b>Mitarbeiter</b>
              <div className="wiw-pdf-chip-grid">
                <button type="button" className={report.workers.length === 0 ? 'active' : ''} aria-pressed={report.workers.length === 0} onClick={() => setReport((current: any) => ({ ...current, workers: [] }))}>Alle Mitarbeiter</button>
                {activeWorkers.map((worker: any) => {
                  const workerId = String(worker.id);
                  const selected = report.workers.includes(workerId);
                  return <button type="button" key={workerId} className={selected ? 'active' : ''} aria-pressed={selected} onClick={() => setReport((current: any) => ({ ...current, workers: selected ? current.workers.filter((item: string) => item !== workerId) : [...current.workers, workerId] }))}>{worker.user_detail?.name || worker.employee_number || 'Mitarbeiter'}</button>;
                })}
              </div>
              <small>Nichts ausgewählt = alle Mitarbeiter</small>
            </div>

            {detailReport ? <>
              <div className="wiw-pdf-filter-block">
                <b>Kunden</b>
                <div className="wiw-pdf-chip-grid">
                  <button type="button" className={(report.clients || []).length === 0 ? 'active' : ''} aria-pressed={(report.clients || []).length === 0} onClick={() => setReport((current: any) => ({ ...current, clients: [], locations: [] }))}>Alle Kunden</button>
                  {reportClients.map((client: any) => {
                    const clientId = String(client.id);
                    const selected = (report.clients || []).includes(clientId);
                    return <button type="button" key={clientId} className={selected ? 'active' : ''} aria-pressed={selected} onClick={() => setReport((current: any) => {
                      const nextClients = selected ? current.clients.filter((item: string) => item !== clientId) : [...current.clients, clientId];
                      const allowedLocationIds = new Set(reportLocations.filter((location: any) => !nextClients.length || nextClients.includes(String(location.client || ''))).map((location: any) => String(location.id)));
                      return { ...current, clients: nextClients, locations: (current.locations || []).filter((item: string) => allowedLocationIds.has(item)) };
                    })}>{client.name || 'Kunde'}</button>;
                  })}
                </div>
                <small>Nichts ausgewählt = alle Kunden</small>
              </div>

              <div className="wiw-pdf-filter-block">
                <b>Einsatzorte</b>
                <div className="wiw-pdf-chip-grid">
                  <button type="button" className={(report.locations || []).length === 0 ? 'active' : ''} aria-pressed={(report.locations || []).length === 0} onClick={() => setReport((current: any) => ({ ...current, locations: [] }))}>Alle Einsatzorte</button>
                  {visibleLocations.map((location: any) => {
                    const locationId = String(location.id);
                    const selected = (report.locations || []).includes(locationId);
                    return <button type="button" key={locationId} className={selected ? 'active' : ''} aria-pressed={selected} onClick={() => setReport((current: any) => ({ ...current, locations: selected ? current.locations.filter((item: string) => item !== locationId) : [...current.locations, locationId] }))}>{location.name || 'Einsatzort'}</button>;
                  })}
                </div>
                <small>{selectedClientIds.size ? 'Einsatzorte passend zu den gewählten Kunden' : 'Nichts ausgewählt = alle Einsatzorte'}</small>
              </div>

              <div className="wiw-pdf-filter-block">
                <b>Freigabestatus</b>
                <div className="wiw-pdf-chip-grid compact">
                  {[
                    ['all', 'Alle erfassten'],
                    ['approved', 'Nur freigegeben'],
                    ['pending', 'Nur offen'],
                  ].map(([value, label]) => <button type="button" key={value} className={report.approval === value ? 'active' : ''} aria-pressed={report.approval === value} onClick={() => setReport((current: any) => ({ ...current, approval: value }))}>{label}</button>)}
                </div>
              </div>
            </> : null}

            <div className="wiw-pdf-filter-block">
              <b>Bereiche</b>
              <div className="wiw-pdf-chip-grid compact">
                {groups.map((choice) => {
                  const selected = report.groups.includes(choice.value);
                  return <button type="button" key={choice.value} className={selected ? 'active' : ''} aria-pressed={selected} onClick={() => setReport((current: any) => ({ ...current, groups: selected ? current.groups.filter((item: string) => item !== choice.value) : [...current.groups, choice.value] }))}>{choice.label}</button>;
                })}
              </div>
              <small>Nichts ausgewählt = alle Bereiche</small>
            </div>

            <div className="attendance-pdf-summary">
              <b>Im Bericht</b>
              <span>{detailReport ? 'Datum · Mitarbeiter · Kunde · Einsatzort · Bereich · Beginn · Ende · Pause · Netto · Notiz · Freigabestatus' : 'Nettoarbeitszeit · Nachtzuschlag 23:00–06:00 · Sonntagszuschlag · abgezogene Pause'}</span>
            </div>
          </div>
          {reportError ? <p className="wiw-pdf-error" role="alert">{reportError}</p> : null}
        <footer className="attendance-pdf-footer">
          <button type="button" className="primary" disabled={reportBusy || !report.date_from || !report.date_to} onClick={() => void downloadAttendanceReport()}>{reportBusy ? 'PDF wird erstellt…' : 'PDF erstellen'}</button>
        </footer>
      </section>
      {reportDateField ? <ScheduleDatePicker
        title="PDF Zeitraum"
        value={report[reportDateField]}
        onSelect={(date) => { setReport((current: any) => ({ ...current, [reportDateField]: date })); setReportDateField(''); }}
        onClose={() => setReportDateField('')}
      /> : null}
    </div>, document.body);
  }

  if (form) {
    const availableWorkers = workers.length ? workers : periodWorkers.map((item) => ({ id: item.id, user_detail: { name: item.name } }));
    return <div className="wiw-attendance-editor" data-testid="phase8-attendance-editor">
      <div className="wiw-attendance-toolbar">
        <button type="button" className="back" aria-label="Zurück" onClick={() => setForm(undefined)}><IonIcon icon={chevronBackOutline} /></button>
        <strong>{form.mode === 'edit' ? 'Zeiteintrag bearbeiten' : 'Zeiteintrag hinzufügen'}</strong>
        <button type="button" className="text-action" disabled={busy} onClick={() => void saveForm()}>{busy ? '…' : 'Speichern'}</button>
      </div>
      <div className="wiw-edit-form">
        {showWorker && <label><span>Mitarbeiter</span><select value={form.worker} disabled={form.mode === 'edit'} onChange={(event) => setForm({ ...form, worker: event.target.value })}><option value="">Bitte auswählen …</option>{availableWorkers.filter((worker: any) => worker.active !== false).map((worker: any) => <option key={worker.id} value={worker.id}>{worker.user_detail?.name || worker.user_detail?.email || worker.employee_number || 'Mitarbeiter'}</option>)}</select></label>}
        <label><span>Beginn</span><input type="datetime-local" value={form.clock_in} onChange={(event) => setForm({ ...form, clock_in: event.target.value })} /></label>
        <label><span>Ende</span><input type="datetime-local" value={form.clock_out} onChange={(event) => setForm({ ...form, clock_out: event.target.value })} /></label>
        <div className="wiw-mobile-pause-editor"><span>Pause</span><div><button type="button" onClick={() => setForm({ ...form, break_minutes: Math.max(0, Number(form.break_minutes || 0) - 5) })}>−</button><b>{Number(form.break_minutes || 0)} Min.</b><button type="button" onClick={() => setForm({ ...form, break_minutes: Number(form.break_minutes || 0) + 5 })}>+</button></div></div>
        {form.mode === 'edit' && <label><span>Änderungsgrund</span><textarea rows={3} placeholder="Warum wird der Eintrag geändert?" value={form.edit_reason} onChange={(event) => setForm({ ...form, edit_reason: event.target.value })} /></label>}
        {message && <div className="wiw-attendance-message">{message}</div>}
      </div>
    </div>;
  }

  if (selectedEntry) {
    const imported = Boolean(selectedEntry.wiw_time_id);
    const selectedName = workerName(selectedEntry);
    return <div className="wiw-attendance-entry-detail" data-testid="phase8-entry-detail">
      <div className="wiw-attendance-toolbar">
        <button type="button" className="back" aria-label="Zurück" onClick={() => setSelectedEntry(undefined)}><IonIcon icon={chevronBackOutline} /></button>
        <strong>Zeiteintrag</strong>
        <div className="wiw-entry-actions">
          {showWorker && <button type="button" aria-label="Zeiteintrag löschen" disabled={busy} onClick={() => void removeEntry(selectedEntry)}><IonIcon icon={trashOutline} /></button>}
          {showWorker && <button type="button" aria-label="Zeiteintrag bearbeiten" onClick={() => openEdit(selectedEntry)}><IonIcon icon={createOutline} /></button>}
        </div>
      </div>
      {imported && <div className="wiw-readonly-banner"><IonIcon icon={informationCircleOutline} /> WIW-Import · historischer Eintrag · durch Admin bearbeitbar</div>}
      <div className="wiw-entry-fields">
        <DetailRow icon={personOutline} label="Wer" value={selectedName} />
        <DetailRow icon={calendarOutline} label="Datum" value={fmtDay(selectedEntry.clock_in)} />
        <DetailRow icon={timeOutline} label="Zeit" value={`${fmtTime(selectedEntry.clock_in)} – ${selectedEntry.clock_out ? fmtTime(selectedEntry.clock_out) : 'läuft'}`} />
        <DetailRow icon={briefcaseOutline} label="Dienstplan" value={shiftDetail ? 'A+' : (selectedEntry.wiw_time_id ? 'WIW' : 'Manuell')} />
        <DetailRow icon={briefcaseOutline} label="Position" value={shiftDetail?.position_name || selectedEntry.shift_title || 'Arbeitszeit'} />
        <DetailRow icon={locationOutline} label="Einsatzort" value={shiftDetail?.location_name || 'Nicht hinterlegt'} />
      </div>
      <button className="wiw-entry-history-button" type="button" onClick={() => setHistoryOpen((value) => !value)}>Eintragsverlauf anzeigen</button>
      {historyOpen && <div className="wiw-entry-history">
        <div><span>Quelle</span><strong>{imported ? 'When I Work Import' : 'A+ Solution'}</strong></div>
        <div><span>Status</span><strong>{selectedEntry.approved ? 'Freigegeben' : 'Nicht freigegeben'}</strong></div>
        {selectedEntry.created_at && <div><span>Erstellt</span><strong>{fmtDate(selectedEntry.created_at)} · {fmtTime(selectedEntry.created_at)}</strong></div>}
        {selectedEntry.updated_at && <div><span>Zuletzt geändert</span><strong>{fmtDate(selectedEntry.updated_at)} · {fmtTime(selectedEntry.updated_at)}</strong></div>}
        {selectedEntry.edit_reason && <div><span>Änderungsgrund</span><strong>{selectedEntry.edit_reason}</strong></div>}
      </div>}
      {message && <div className="wiw-attendance-message floating">{message}</div>}
    </div>;
  }

  if (period && (!showWorker || selectedWorker)) {
    const timesheetName = showWorker ? (currentWorker?.name || workerEntries[0]?.worker_name || 'Mitarbeiter') : '';
    return <div className="wiw-worker-timesheet" data-testid="phase8-worker-timesheet">
      <div className="wiw-attendance-toolbar">
        <button type="button" className="back" aria-label="Zurück" onClick={() => showWorker ? setSelectedWorker(undefined) : setSelected(undefined)}><IonIcon icon={chevronBackOutline} /></button>
        <strong>{shortLabel(period.start, period.end)}{showWorker ? ' · Stundenzettel' : ''}</strong>
        {showWorker ? <button type="button" className="icon-action" aria-label="Zeiteintrag hinzufügen" onClick={() => openCreate(selectedWorker)}><IonIcon icon={addOutline} /></button> : <span />}
      </div>
      {showWorker && <div className="wiw-timesheet-person"><span className="wiw-worker-avatar small">{initials(timesheetName)}</span><strong>{timesheetName}</strong></div>}
      <div className="wiw-timesheet-days">
        {groupedDays.map(([day, entries]) => {
          const dayMinutes = entries.reduce((sum, entry) => sum + entryMinutes(entry), 0);
          return <section key={day}>
            <div className="wiw-timesheet-day-head"><span>{fmtDay(entries[0].clock_in)}</span><strong>{hoursNumber(dayMinutes)}</strong></div>
            {entries.map((entry) => <button type="button" className="wiw-timesheet-entry" key={entry.id} onClick={() => setSelectedEntry(entry)}>
              <span>{fmtTime(entry.clock_in)} – {entry.clock_out ? fmtTime(entry.clock_out) : 'läuft'} {entry.wiw_time_id ? '(WIW)' : ''}</span>
            </button>)}
          </section>;
        })}
        {!workerEntries.length && <div className="wiw-period-empty">Keine Arbeitszeiten in diesem Zeitraum.</div>}
      </div>
      <div className="wiw-timesheet-total"><span>Bezahlte Gesamtstunden</span><strong>{hoursNumber(workerMinutes)}</strong></div>
    </div>;
  }

  if (period && showWorker) {
    return <div className="wiw-period-workers" data-testid="phase8-period-workers">
      <div className="wiw-attendance-toolbar">
        <button type="button" className="back" aria-label="Abrechnungszeiträume" onClick={() => setSelected(undefined)}><IonIcon icon={chevronBackOutline} /></button>
        <strong>{shortLabel(period.start, period.end)}</strong>
        <button type="button" className="icon-action" aria-label="Zeiteintrag hinzufügen" onClick={() => openCreate()}><IonIcon icon={addOutline} /></button>
      </div>
      <div className="wiw-worker-list">
        {periodWorkers.map((item) => {
          const worker = workerMap.get(item.id);
          const avatar = worker?.user_detail?.avatar;
          return <button type="button" className="wiw-worker-row" key={item.id} onClick={() => setSelectedWorker(item.id)}>
            <span className="wiw-worker-avatar">{avatar ? <img src={avatar} alt="" loading="lazy" /> : initials(item.name)}</span>
            <strong>{item.name}</strong>
          </button>;
        })}
        {!periodWorkers.length && <div className="wiw-period-empty">Keine Mitarbeiter mit Arbeitszeiten in diesem Zeitraum.</div>}
      </div>
      {message && <div className="wiw-attendance-message floating">{message}</div>}
    </div>;
  }

  return <div className="wiw-pay-periods" data-testid="phase8-pay-periods">
    <div className="wiw-mobile-screen-title">{showWorker ? 'Team-Zeiterfassung' : 'Meine Arbeitszeiten'}</div>
    <div className="wiw-attendance-role-note">
      <b>{showWorker ? 'Abrechnungszeiträume' : 'Deine Zeiterfassung'}</b>
      <span>{showWorker ? 'Einträge, Mitarbeiter und Gesamtstunden pro Monat auf einen Blick.' : 'Monate ohne erfasste Arbeitszeit sind deutlich als leer markiert.'}</span>
    </div>
    {showWorker && <div className="wiw-attendance-admin-tools">
      <button type="button" onClick={() => { setReportMode('summary'); setReportOpen(true); }}><IonIcon icon={documentTextOutline} /><span><b>Arbeitszeit PDF</b><small>Summen nach Mitarbeiter</small></span></button>
      {isAdmin ? <button type="button" onClick={() => { setReportMode('details'); setReportOpen(true); }}><IonIcon icon={documentTextOutline} /><span><b>Zeiteinträge PDF</b><small>Einzelne Zeiten mit Status und Einsatzort</small></span></button> : null}
    </div>}
    {showWorker && pendingApprovals.length > 0 && <section className="wiw-pending-approvals">
      <header><b>Offene Freigaben</b><span>{pendingApprovals.length}</span></header>
      {pendingApprovals.map((entry: any) => <button type="button" key={entry.id} onClick={() => openApproval(entry)}>
        <span><b>{entry.worker_name}</b><small>{fmtDay(entry.clock_in)} · {fmtTime(entry.clock_in)}–{entry.clock_out ? fmtTime(entry.clock_out) : '–'} · Pause {entry.effective_break_minutes ?? entry.break_minutes ?? 0} Min.</small></span>
        <em>Prüfen</em>
      </button>)}
    </section>}
    {periods.map((item) => {
      const bucket = historyIndex.months.get(item.key);
      const count = bucket?.entries.length || 0;
      const minutes = bucket?.minutes || 0;
      const hasTime = count > 0;
      return <button type="button" className={`wiw-period-row ${hasTime ? 'has-time' : 'is-empty'}`} key={item.key} onClick={() => { setSelected(item.key); setSelectedWorker(undefined); setSelectedEntry(undefined); }}>
        <strong>{item.label}</strong>
        <small className="wiw-period-meta">{hasTime ? `${count} Einträge · ${showWorker ? `${bucket?.workers.size || 0} Mitarbeiter · ` : ''}${hoursFormatter.format(minutes / 60)} Std.` : showWorker ? 'Keine Zeiteinträge im Team' : 'Keine Arbeitszeit erfasst'}</small>
        <span className={`wiw-period-circle ${hasTime ? 'has-data' : 'empty'}`} aria-label={hasTime ? 'Zeiten vorhanden' : 'Keine Zeiten vorhanden'}>{hasTime ? '✓' : '–'}</span>
      </button>;
    })}
  </div>;
}

export default React.memo(Phase8MobileAttendance);

function DetailRow({ icon, label, value }: { icon: string; label: string; value: string }) {
  return <div className="wiw-entry-field">
    <IonIcon icon={icon} />
    <div><small>{label}</small><strong>{value}</strong></div>
  </div>;
}
