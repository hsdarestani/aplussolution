import React, { useState } from 'react';
import { api } from './api';
import './assistant.css';

type Configuration = {
  enabled: boolean;
  allow_managers: boolean;
  model: string;
  models: string[];
  provider_configured: boolean;
  summary: {
    requests: number; input_tokens: number; output_tokens: number;
    average_ms: number | null; failures: number; estimated_usd: string | null;
  };
  audit: { created_at: string; actor_id: number; operation: string; tool: string; outcome: string; latency_ms: number }[];
};

export default function AssistantConfiguration() {
  const [data, setData] = useState<Configuration>();
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);

  async function update(save = false) {
    setBusy(true);
    setMessage('');
    try {
      const options = save && data ? {
        method: 'PATCH',
        body: JSON.stringify({ enabled: data.enabled, allow_managers: data.allow_managers, model: data.model }),
      } : {};
      setData(await api<Configuration>('assistant/configuration/', options));
      if (save) {
        window.dispatchEvent(new Event('assistant-configuration-changed'));
        setMessage('Einstellungen gespeichert.');
      }
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Anfrage fehlgeschlagen.');
    } finally {
      setBusy(false);
    }
  }

  return <details className="panel assistant-settings" onToggle={event => {
    if (event.currentTarget.open && !data && !busy) void update();
  }}>
    <summary>KI-Assistent · Verwaltung</summary>
    {busy && <p role="status">Wird geladen …</p>}
    {message && <p role="status">{message}</p>}
    {!data && !busy && <button type="button" onClick={() => void update()}>Laden</button>}
    {data && <>
      <label><input type="checkbox" checked={data.enabled} onChange={event => setData({ ...data, enabled: event.target.checked })} /> Assistent aktiv</label>
      <label><input type="checkbox" checked={data.allow_managers} onChange={event => setData({ ...data, allow_managers: event.target.checked })} /> Zugriff für Disposition freigeben</label>
      <label>KI-Modell <select value={data.model} onChange={event => setData({ ...data, model: event.target.value })}>
        <option value="">Serverstandard</option>
        {data.models.map(model => <option key={model} value={model}>{model}</option>)}
      </select></label>
      <p>{data.provider_configured ? 'KI-Anbieter konfiguriert' : 'KI-Anbieter benötigt eine Serverkonfiguration'}</p>
      <button type="button" disabled={busy} onClick={() => void update(true)}>Speichern</button>
      <h3>Letzte 30 Tage</h3>
      <dl className="assistant-metrics">
        <dt>Anfragen</dt><dd>{data.summary.requests}</dd>
        <dt>Tokens (Ein-/Ausgabe)</dt><dd>{data.summary.input_tokens} / {data.summary.output_tokens}</dd>
        <dt>Fehler</dt><dd>{data.summary.failures}</dd>
        <dt>Mittlere Antwortzeit</dt><dd>{Math.round(data.summary.average_ms ?? 0)} ms</dd>
        <dt>Geschätzte KI-Kosten</dt><dd>{data.summary.estimated_usd ? data.summary.estimated_usd + ' USD' : 'Keine Kostendaten'}</dd>
      </dl>
      <details><summary>Audit-Verlauf</summary>
        <ul>{data.audit.map((item, index) => <li key={index}>{new Date(item.created_at).toLocaleString('de-DE', { timeZone: 'Europe/Berlin' })} · #{item.actor_id ?? '—'} · {item.operation} · {item.tool || '—'} · {item.outcome} · {item.latency_ms} ms</li>)}</ul>
      </details>
    </>}
  </details>;
}
