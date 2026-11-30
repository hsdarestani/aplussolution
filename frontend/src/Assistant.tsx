import React, { FormEvent, useEffect, useRef, useState } from 'react';
import { IonIcon } from '@ionic/react';
import { Capacitor, type PluginListenerHandle } from '@capacitor/core';
import { Keyboard } from '@capacitor/keyboard';
import { addOutline, copyOutline, listOutline, refreshOutline, sendOutline, sparklesOutline, stopOutline } from 'ionicons/icons';
import { api, apiBlob, apiResponse } from './api';
import { openAkte } from './entityNavigation';
import { deliverAssistantFile } from './assistantFiles';
import { cellLabel, contextLabel, instantLabel, label, Language, message, order, Row, tr, Turn, warning } from './assistantText';
import './assistant.css';

const base = 'assistant/conversations/';
const suggestions = [
  'Welche Schichten sind nächste Woche offen?',
  'Welche Kunden hatten letzten Monat die meisten Einsatzstunden?',
  'Zeige die Arbeitsstunden aller Mitarbeiter im letzten Kalendermonat.',
];

type Conversation = { id: string; title: string; updated_at: string };
type Loaded = Conversation & { turns: Turn[]; has_more: boolean };
type Evidence = { rows: Row[]; count: number; page_size: number; as_of: string };
type Format = 'pdf' | 'xlsx' | 'csv';
type Action = 'download' | 'open' | 'share';

function reportPath(conversation: string, turn: string) {
  return `${base}${conversation}/turns/${turn}/evidence/`;
}

function DataTable({ rows, lang }: { rows: Row[]; lang: Language }) {
  if (!rows.length) return <p>{tr(lang, 'Keine passenden Datensätze.', 'No matching records.', 'رکورد منطبق پیدا نشد.')}</p>;
  const columns = order.filter(key => rows.some(row => Object.hasOwn(row, key)));
  return <div className="assistant-table" tabIndex={0}><table><thead><tr>{columns.map(key => <th key={key} scope="col">{label(key, lang)}</th>)}</tr></thead>
    <tbody>{rows.map((row, index) => <tr key={index}>{columns.map(key => <td key={key}>
      {key === 'name' && row.entity && (row.kind === 'worker' || row.kind === 'client')
        ? <button className="assistant-entity" type="button" onClick={() => openAkte(row.kind as 'worker' | 'client', String(row.entity))}>{cellLabel(key, row[key], lang)}</button>
        : cellLabel(key, row[key], lang)}
    </td>)}</tr>)}</tbody>
  </table></div>;
}

function Summary({ rows, lang }: { rows: Row[]; lang: Language }) {
  if (rows.length !== 1 || !Object.hasOwn(rows[0], 'worked_shifts')) return <DataTable rows={rows} lang={lang} />;
  const row = rows[0];
  const keys = ['worked_shifts', 'working_days', 'net_minutes', 'average_minutes', 'gross_minutes', 'break_minutes',
    'entries', 'unlinked_entries', 'historical_entries', 'pending_entries_included'];
  return <div className="assistant-summary">
    {row.name && <div className="assistant-summary-person">
      {row.entity && (row.kind === 'worker' || row.kind === 'client')
        ? <button className="assistant-entity" type="button" onClick={() => openAkte(row.kind as 'worker' | 'client', String(row.entity))}>{String(row.name)}</button>
        : <strong>{String(row.name)}</strong>}
      {row.period && <span>{cellLabel('period', row.period, lang)}</span>}
    </div>}
    <dl>{keys.filter(key => row[key] != null && (!['unlinked_entries', 'historical_entries', 'pending_entries_included'].includes(key) || row[key])).map(key =>
      <div key={key}><dt>{label(key, lang)}</dt><dd>{cellLabel(key, row[key], lang)}</dd></div>)}</dl>
  </div>;
}

function Answer({ turn, conversation, regenerate, disabled }: {
  turn: Turn; conversation: string; regenerate: () => void; disabled: boolean;
}) {
  const { result, plan } = turn;
  const lang = plan.language || 'de';
  const [evidence, setEvidence] = useState<Evidence>();
  const [page, setPage] = useState(1);
  const [table, setTable] = useState<'rows' | 'totals'>('rows');
  const [format, setFormat] = useState<Format>(plan.export || 'pdf');
  const [feedback, setFeedback] = useState('');
  const [busy, setBusy] = useState(false);

  async function load(next: number, nextTable = table) {
    setBusy(true);
    setFeedback('');
    try {
      const data = await api<Evidence>(`${reportPath(conversation, turn.id)}?page=${next}&table=${nextTable}`);
      setEvidence(data);
      setPage(next);
      setTable(nextTable);
    } catch (error) {
      setFeedback(error instanceof Error ? error.message : 'Abruf fehlgeschlagen.');
    } finally {
      setBusy(false);
    }
  }

  async function file(action: Action) {
    setBusy(true);
    setFeedback('');
    try {
      const { blob } = await apiBlob(`${reportPath(conversation, turn.id)}?file=${format}`);
      await deliverAssistantFile(blob, `Aplus-Bericht.${format}`, action);
    } catch (error) {
      setFeedback(error instanceof Error ? error.message : 'Datei konnte nicht geöffnet werden.');
    } finally {
      setBusy(false);
    }
  }

  async function copy() {
    const lines = [message(turn)];
    if (result.status === 'ok') {
      lines.push(contextLabel(plan), `${tr(lang, 'Quelle', 'Source', 'منبع')}: ${result.source}`);
      if (result.as_of) lines.push(instantLabel(result.as_of, lang));
      for (const row of [...(result.totals ?? []), ...(result.preview ?? [])]) {
        lines.push(order.filter(key => Object.hasOwn(row, key))
          .map(key => `${label(key, lang)}: ${cellLabel(key, row[key], lang)}`).join(' · '));
      }
      for (const [key, value] of Object.entries(result.warnings ?? {})) lines.push(`${warning(key, lang)} (${value})`);
    }
    try {
      await navigator.clipboard.writeText(lines.join('\n'));
      setFeedback(tr(lang, 'Kopiert', 'Copied', 'کپی شد'));
    } catch {
      setFeedback('Kopieren ist auf diesem Gerät nicht verfügbar.');
    }
  }

  return <div className="assistant-answer" dir={lang === 'fa' ? 'rtl' : undefined} lang={lang}>
    <strong>{message(turn)}</strong>
    {result.choices?.length ? <ul>{result.choices.map(choice => <li key={choice.code}>{choice.name} · {choice.code}</li>)}</ul> : null}
    {result.status === 'ok' && <>
      <p className="assistant-meta">{contextLabel(plan)}</p>
      <p className="assistant-meta">{tr(lang, 'Quelle', 'Source', 'منبع')} {result.source}
        {result.as_of && ` · ${tr(lang, 'Abruf', 'Read at', 'زمان خواندن')} ${instantLabel(result.as_of, lang)}`}
        {result.freshness && ` · ${tr(lang, 'Letzte Änderung', 'Latest change', 'آخرین تغییر')} ${instantLabel(result.freshness, lang)}`}
      </p>
      {!!result.totals?.length && <Summary rows={result.totals} lang={lang} />}
      {!!result.preview?.length && <DataTable rows={result.preview} lang={lang} />}
      {!result.row_count && <p className="assistant-meta">{tr(lang, 'Keine passenden Nachweise im Zeitraum.', 'No matching records for the period.', 'برای این بازه رکورد منطبقی پیدا نشد.')}</p>}
      {!!result.warnings && Object.keys(result.warnings).length > 0 && <ul className="assistant-warnings">
        {Object.entries(result.warnings).map(([key, amount]) => <li key={key}>{warning(key, lang)} ({amount})</li>)}
      </ul>}
      {plan.tool === 'employees_without_shift' && <p className="assistant-meta">{tr(lang,
        'Verfügbarkeit wurde nicht geprüft.', 'Availability was not checked.', 'دردسترس‌بودن بررسی نشده است.')}</p>}
      <details onToggle={event => { if (event.currentTarget.open && !evidence && !busy) void load(1); }}>
        <summary>{tr(lang, 'Nachweise', 'Records', 'رکوردها')} ({result.row_count ?? 0})</summary>
        {busy && <p role="status">…</p>}
        {evidence && <>
          <p className="assistant-meta">{tr(lang, 'Aktueller Datenabruf', 'Live data read', 'خواندن داده فعلی')} {instantLabel(evidence.as_of, lang)}</p>
          <DataTable rows={evidence.rows} lang={lang} />
          <div className="assistant-actions">
            <button type="button" disabled={busy || page <= 1} onClick={() => void load(page - 1)} aria-label="Vorherige Seite">‹</button>
            <span>{page} / {Math.max(1, Math.ceil(evidence.count / evidence.page_size))}</span>
            <button type="button" disabled={busy || page * evidence.page_size >= evidence.count} onClick={() => void load(page + 1)} aria-label="Nächste Seite">›</button>
            {(result.total_count ?? 0) > (result.totals?.length ?? 0) &&
              <button type="button" disabled={busy} onClick={() => void load(1, table === 'rows' ? 'totals' : 'rows')}>
                {table === 'rows' ? tr(lang, 'Alle Summen', 'All totals', 'همه جمع‌ها') : tr(lang, 'Einzelbelege', 'Individual records', 'رکوردهای منفرد')}
              </button>}
          </div>
        </>}
      </details>
      <details className="assistant-export" open={plan.export ? true : undefined}>
        <summary>{tr(lang, 'Bericht exportieren', 'Export report', 'خروجی گزارش')}</summary>
        <div className="assistant-actions">
          <select aria-label="Dateiformat" value={format} onChange={event => setFormat(event.target.value as Format)}>
            <option value="pdf">PDF</option><option value="xlsx">Excel</option><option value="csv">CSV</option>
          </select>
          <button type="button" disabled={busy} onClick={() => void file('download')}>{tr(lang, 'Herunterladen', 'Download', 'دانلود')}</button>
          <button type="button" disabled={busy} onClick={() => void file('open')}>{tr(lang, 'Öffnen', 'Open', 'باز کردن')}</button>
          <button type="button" disabled={busy} onClick={() => void file('share')}>{tr(lang, 'Teilen', 'Share', 'اشتراک')}</button>
        </div>
      </details>
    </>}
    <div className="assistant-actions">
      <button type="button" onClick={() => void copy()}><IonIcon icon={copyOutline} /> {tr(lang, 'Kopieren', 'Copy', 'کپی')}</button>
      <button type="button" disabled={disabled} onClick={regenerate}><IonIcon icon={refreshOutline} /> {tr(lang, 'Neu beantworten', 'Regenerate', 'پاسخ دوباره')}</button>
    </div>
    {feedback && <p role="status">{feedback}</p>}
  </div>;
}

async function readEvents(response: Response, consume: (event: { event: string; turn?: Turn; state?: string }) => void) {
  if (!response.body) {
    for (const line of (await response.text()).split('\n')) if (line.trim()) consume(JSON.parse(line));
    return;
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let pending = '';
  try {
    while (true) {
      const { value, done } = await reader.read();
      pending += decoder.decode(value, { stream: !done });
      const lines = pending.split('\n');
      pending = lines.pop() || '';
      for (const line of lines) if (line.trim()) consume(JSON.parse(line));
      if (done) break;
    }
    if (pending.trim()) consume(JSON.parse(pending));
  } finally {
    reader.releaseLock();
  }
}

function useAssistantViewport() {
  const shell = useRef<HTMLElement>(null);

  useEffect(() => {
    const panel = shell.current;
    const app = panel?.closest('ion-app');
    const tabBar = app?.querySelector('.mobile-tabbar');
    if (!panel || !app || !tabBar) return;

    const mobile = window.matchMedia('(max-width: 900px)');
    const viewport = window.visualViewport;
    let keyboardHeight = 0;
    let closedBottom = 0;
    let frame = 0;
    let disposed = false;
    const nativeListeners: PluginListenerHandle[] = [];

    const update = () => {
      if (!mobile.matches) {
        panel.style.removeProperty('--assistant-available-height');
        delete panel.dataset.keyboardOpen;
        return;
      }

      const layoutBottom = Math.min(window.innerHeight, app.getBoundingClientRect().bottom);
      const visibleBottom = Math.min(layoutBottom, viewport ? viewport.offsetTop + viewport.height : layoutBottom);
      const focused = panel.contains(document.activeElement) && document.activeElement?.matches('input, textarea');
      if (!focused && !keyboardHeight) closedBottom = visibleBottom;
      if (!closedBottom) closedBottom = visibleBottom;

      // iOS can resize the app body, resize the visual viewport, or report the
      // keyboard before either resize. Use the smallest bottom edge just once.
      const keyboardOpen = keyboardHeight > 0 || Boolean(focused && closedBottom - visibleBottom > 100);
      const usableBottom = keyboardHeight > 0
        ? Math.min(visibleBottom, closedBottom - keyboardHeight)
        : visibleBottom;
      const reserved = keyboardOpen ? 8 : tabBar.getBoundingClientRect().height + 8;
      const available = Math.max(0, Math.floor(usableBottom - panel.getBoundingClientRect().top - reserved));
      panel.style.setProperty('--assistant-available-height', `${available}px`);
      panel.dataset.keyboardOpen = String(keyboardOpen);
    };

    const schedule = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(update);
    };
    const resize = new ResizeObserver(schedule);
    resize.observe(app);
    resize.observe(tabBar);
    window.addEventListener('resize', schedule);
    viewport?.addEventListener('resize', schedule);
    viewport?.addEventListener('scroll', schedule);
    panel.addEventListener('focusin', schedule);
    panel.addEventListener('focusout', schedule);

    if (Capacitor.isNativePlatform()) {
      const keep = async (listener: Promise<PluginListenerHandle>) => {
        try {
          const handle = await listener;
          if (disposed) await handle.remove();
          else nativeListeners.push(handle);
        } catch {
          // Older hosts can still use the visual viewport and app resize events.
        }
      };
      void keep(Keyboard.addListener('keyboardWillShow', event => {
        keyboardHeight = event.keyboardHeight;
        schedule();
      }));
      void keep(Keyboard.addListener('keyboardDidShow', event => {
        keyboardHeight = event.keyboardHeight;
        schedule();
      }));
      void keep(Keyboard.addListener('keyboardDidHide', () => {
        keyboardHeight = 0;
        schedule();
      }));
    }

    update();
    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
      resize.disconnect();
      window.removeEventListener('resize', schedule);
      viewport?.removeEventListener('resize', schedule);
      viewport?.removeEventListener('scroll', schedule);
      panel.removeEventListener('focusin', schedule);
      panel.removeEventListener('focusout', schedule);
      for (const listener of nativeListeners) void listener.remove();
    };
  }, []);

  return shell;
}

export default function Assistant() {
  const shell = useAssistantViewport();
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [current, setCurrent] = useState<Loaded>();
  const [openHistory, setOpenHistory] = useState(false);
  const [question, setQuestion] = useState('');
  const [phase, setPhase] = useState('');
  const [error, setError] = useState('');
  const [offline, setOffline] = useState(!navigator.onLine);
  const [loading, setLoading] = useState(false);
  const [historyPage, setHistoryPage] = useState(1);
  const [rename, setRename] = useState<string>();
  const run = useRef<{ conversation: string; id: string; controller: AbortController } | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const noteError = (caught: unknown) => setError(caught instanceof Error ? caught.message : 'Anfrage fehlgeschlagen.');

  async function loadList(signal?: AbortSignal) {
    const data = await api<{ conversations: Conversation[] }>(base, { signal });
    setConversations(data.conversations);
  }

  useEffect(() => {
    const controller = new AbortController();
    const sync = () => setOffline(!navigator.onLine);
    window.addEventListener('online', sync);
    window.addEventListener('offline', sync);
    setLoading(true);
    void loadList(controller.signal).catch(caught => {
      if (!controller.signal.aborted) noteError(caught);
    }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => {
      controller.abort();
      run.current?.controller.abort();
      window.removeEventListener('online', sync);
      window.removeEventListener('offline', sync);
    };
  }, []);

  async function select(id: string, previous = false) {
    setLoading(true);
    setError('');
    try {
      const page = previous ? historyPage + 1 : 1;
      const next = await api<Loaded>(`${base}${id}/?page=${page}`);
      setCurrent(old => previous && old?.id === id ? { ...next, turns: [...next.turns, ...old.turns] } : next);
      setHistoryPage(page);
      setOpenHistory(false);
    } catch (caught) {
      noteError(caught);
    } finally {
      setLoading(false);
    }
  }

  function updateTurn(id: string, turn: Turn, optimisticId = turn.id) {
    setCurrent(old => {
      if (old?.id !== id) return old;
      const turns = old.turns.some(item => item.id === optimisticId)
        ? old.turns.map(item => item.id === optimisticId ? turn : item) : [...old.turns, turn];
      return { ...old, turns };
    });
  }

  async function send(text: string, regenerate?: string) {
    if (!text.trim() || offline || phase || loading) return;
    setPhase('starting');
    setError('');
    let id = current?.id;
    const turnId = crypto.randomUUID();
    const controller = new AbortController();
    try {
      if (!id) {
        const item = await api<Conversation>(base, { method: 'POST', signal: controller.signal });
        id = item.id;
        setCurrent({ ...item, turns: [], has_more: false });
        setHistoryPage(1);
        setConversations(list => [item, ...list]);
      }
      run.current = { conversation: id, id: turnId, controller };
      updateTurn(id, { id: turnId, question: text, state: 'running', result: { status: '' }, plan: {} });
      setQuestion('');
      requestAnimationFrame(() => bottom.current?.scrollIntoView({ block: 'nearest' }));
      const response = await apiResponse(`${base}${id}/turns/`, {
        method: 'POST', signal: controller.signal,
        body: JSON.stringify({ id: turnId, ...(regenerate ? { regenerate } : { question: text }) }),
      });
      if (response.headers.get('content-type')?.includes('application/x-ndjson')) {
        let finished = false;
        await readEvents(response, event => {
          if (event.turn && id) {
            finished = true;
            updateTurn(id, event.turn, turnId);
          }
          if (event.state) setPhase(event.state);
        });
        if (!finished && !controller.signal.aborted) throw new Error('Die Antwort wurde unterbrochen.');
      } else {
        const data = await response.json() as { turn: Turn };
        updateTurn(id, data.turn, turnId);
      }
      requestAnimationFrame(() => bottom.current?.scrollIntoView({ block: 'nearest' }));
      void loadList().catch(() => {});
    } catch (caught) {
      if (!controller.signal.aborted) {
        noteError(caught);
        if (id) updateTurn(id, { id: turnId, question: text, state: 'error', plan: {}, result: { status: 'error' } });
      }
    } finally {
      run.current = null;
      setPhase('');
    }
  }

  async function stop(target = run.current) {
    if (!target) return;
    try {
      await api(`${base}${target.conversation}/turns/${target.id}/cancel/`, { method: 'POST' });
      target.controller.abort();
      await select(target.conversation);
    } catch (caught) {
      noteError(caught);
    }
  }

  async function renameConversation(event: FormEvent) {
    event.preventDefault();
    if (!current || !rename?.trim()) return;
    setLoading(true);
    try {
      const saved = await api<Conversation>(`${base}${current.id}/`, { method: 'PATCH', body: JSON.stringify({ title: rename }) });
      setCurrent(old => old && { ...old, ...saved });
      setConversations(items => items.map(item => item.id === saved.id ? saved : item));
      setRename(undefined);
    } catch (caught) {
      noteError(caught);
    } finally {
      setLoading(false);
    }
  }

  async function remove() {
    if (!current || !window.confirm('Dieses Gespräch löschen?')) return;
    setLoading(true);
    try {
      await api(`${base}${current.id}/`, { method: 'DELETE' });
      setConversations(items => items.filter(item => item.id !== current.id));
      setCurrent(undefined);
      setRename(undefined);
      setHistoryPage(1);
    } catch (caught) {
      noteError(caught);
    } finally {
      setLoading(false);
    }
  }

  const disabled = Boolean(phase || loading || offline);
  const lastRunning = current?.turns.find(turn => turn.state === 'running');
  return <section ref={shell} className="assistant-shell" aria-label="KI-Assistent">
    <header className="assistant-toolbar">
      <div><IonIcon icon={sparklesOutline} /><strong>{current?.title || 'KI-Assistent'}</strong></div>
      <div className="assistant-actions">
        <button type="button" disabled={Boolean(phase || loading)} aria-expanded={openHistory} onClick={() => setOpenHistory(!openHistory)}><IonIcon icon={listOutline} /> Verlauf</button>
        <button type="button" disabled={Boolean(phase || loading)} onClick={() => {
          setCurrent(undefined); setRename(undefined); setHistoryPage(1); setOpenHistory(false); setQuestion(''); setError('');
        }}><IonIcon icon={addOutline} /> Neu</button>
      </div>
    </header>
    {openHistory && <aside className="assistant-history">
      {conversations.length
        ? conversations.map(item => <button type="button" key={item.id} disabled={loading} aria-current={current?.id === item.id} onClick={() => {
          setRename(undefined); setQuestion(''); void select(item.id);
        }}>{item.title}<small>{instantLabel(item.updated_at, 'de')}</small></button>)
        : <p>Noch keine Gespräche.</p>}
    </aside>}
    {current && <div className="assistant-actions assistant-conversation-actions">
      <button type="button" disabled={disabled} onClick={() => setRename(current.title)}>Umbenennen</button>
      <button type="button" disabled={disabled} onClick={() => void remove()}>Löschen</button>
    </div>}
    {rename !== undefined && <form className="assistant-actions assistant-rename" onSubmit={renameConversation}>
      <input aria-label="Gesprächstitel" maxLength={120} value={rename} onChange={event => setRename(event.target.value)} required />
      <button type="submit" disabled={disabled}>Speichern</button><button type="button" onClick={() => setRename(undefined)}>Abbrechen</button>
    </form>}
    <div className="assistant-thread">
      {!current?.turns.length && <div className="assistant-empty">
        <div className="assistant-mark"><IonIcon icon={sparklesOutline} /></div>
        <h2>Was möchten Sie wissen?</h2>
        <p>Fragen Sie nach Arbeitszeiten, Dienstplänen oder Einsatzstunden.</p>
        <div className="assistant-suggestions">{suggestions.map(text => <button key={text} type="button" disabled={disabled} onClick={() => void send(text)}>{text}</button>)}</div>
      </div>}
      {current?.has_more && <button type="button" disabled={disabled} onClick={() => void select(current.id, true)}>Ältere Nachrichten laden</button>}
      {current?.turns.map(turn => <article key={turn.id}>
        <p className="assistant-question" dir="auto">{turn.question}</p>
        {turn.state === 'running'
          ? <p className="assistant-progress" role="status">{phase === 'reporting' ? 'Daten werden ausgewertet …' : 'Frage wird verarbeitet …'}</p>
          : <Answer turn={turn} conversation={current.id} disabled={disabled} regenerate={() => void send(turn.question, turn.id)} />}
      </article>)}
      <div ref={bottom} />
    </div>
    <footer className="assistant-footer">
      {loading && <p role="status">Wird geladen …</p>}
      {offline && <p role="status">Offline. Fragen können gesendet werden, sobald die Verbindung wieder da ist.</p>}
      {error && <p role="alert">{error}</p>}
      <form className="assistant-composer" onSubmit={event => { event.preventDefault(); void send(question); }}>
        <textarea aria-label="Frage" placeholder="Frage eingeben …" maxLength={1000} rows={2} value={question} dir="auto" onChange={event => setQuestion(event.target.value)} />
        {phase || lastRunning
          ? <button type="button" className="assistant-send" disabled={!run.current && !lastRunning?.created_at} onClick={() => {
            if (run.current) void stop();
            else if (current && lastRunning) void stop({ conversation: current.id, id: lastRunning.id, controller: new AbortController() });
          }} aria-label="Antwort stoppen"><IonIcon icon={stopOutline} /></button>
          : <button type="submit" className="assistant-send" disabled={disabled || !question.trim()} aria-label="Frage senden"><IonIcon icon={sendOutline} /></button>}
      </form>
    </footer>
  </section>;
}
