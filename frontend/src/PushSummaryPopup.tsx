import { useEffect, useRef, useState } from 'react';
import { Capacitor } from '@capacitor/core';
import { api } from './api';

type Notice = { id: string; title: string; body: string; created_at: string };
type Batch = { id: string; notifications: Notice[] };

export default function PushSummaryPopup() {
  const [batches, setBatches] = useState<Batch[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const token = useRef('');
  const loading = useRef(false);
  const acknowledging = useRef(false);
  const reload = useRef<() => void>(() => {});
  useEffect(() => {
    if (!Capacitor.isNativePlatform()) return;
    let active = true;
    const sync = async () => {
      const current = localStorage.getItem('access') || '';
      if (current !== token.current) {
        token.current = current;
        setBatches([]);
      }
      if (!current || loading.current || acknowledging.current) return;
      loading.current = true;
      try {
        const response = await api('push/summaries/');
        if (active && current === (localStorage.getItem('access') || '')) {
          setBatches(Array.isArray(response?.batches) ? response.batches : []);
        }
      } catch { /* No popup on unavailable backend; retry on resume. */ }
      finally { loading.current = false; }
    };
    reload.current = () => { void sync(); };
    const resume = () => { if (!document.hidden) void sync(); };
    const session = () => { if ((localStorage.getItem('access') || '') !== token.current) void sync(); };
    const events = ['focus', 'pageshow', 'aplus-app-resume', 'aplus-notifications-refresh'];
    events.forEach(event => window.addEventListener(event, resume));
    document.addEventListener('visibilitychange', resume);
    const interval = window.setInterval(session, 1000);
    void sync();
    return () => {
      active = false;
      window.clearInterval(interval);
      events.forEach(event => window.removeEventListener(event, resume));
      document.removeEventListener('visibilitychange', resume);
    };
  }, []);
  const dismiss = async () => {
    if (busy) return;
    const current = token.current;
    const ids = batches.map(batch => batch.id);
    acknowledging.current = true;
    setBusy(true);
    setError(false);
    try {
      await api('push/summaries/', { method: 'POST', body: JSON.stringify({ ids }) });
      if (current === token.current) setBatches([]);
    } catch { setError(true); }
    finally { acknowledging.current = false; setBusy(false); reload.current(); }
  };
  if (!batches.length || !token.current) return null;
  const notices = Array.from(new Map(batches.flatMap(batch => batch.notifications).map(item => [item.id, item])).values());
  return <div role="dialog" aria-modal="true" aria-labelledby="push-summary-title" style={{position:'fixed',inset:0,zIndex:2147483001,background:'rgba(15,23,42,.58)',display:'grid',placeItems:'center',padding:'20px'}}>
    <section style={{width:'100%',maxWidth:460,maxHeight:'78dvh',overflow:'auto',background:'var(--ion-background-color, #fff)',color:'var(--ion-text-color, #15263e)',borderRadius:18,padding:20,boxShadow:'0 16px 48px #0004'}}>
      <h2 id="push-summary-title" style={{margin:'0 0 8px',fontSize:21}}>Neue Benachrichtigungen</h2>
      <p>{notices.length} Ereignisse im Überblick</p>
      {notices.map(item => <article key={item.id} style={{padding:'12px 0',borderTop:'1px solid #8794a544'}}>
        <strong>{item.title}</strong>
        <div style={{whiteSpace:'pre-wrap',marginTop:4,overflowWrap:'anywhere'}}>{item.body}</div>
        <small>{new Date(item.created_at).toLocaleString('de-DE',{timeZone:'Europe/Berlin'})}</small>
      </article>)}
      {error && <p role="alert">Bitte erneut versuchen.</p>}
      <button type="button" disabled={busy} onClick={() => void dismiss()} style={{width:'100%',background:'#18395d',color:'#fff',borderRadius:10,padding:14,fontWeight:700}}>Schließen</button>
    </section>
  </div>;
}
