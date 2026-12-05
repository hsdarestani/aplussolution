import React, { useEffect, useId, useRef, useState } from 'react';
import { IonIcon } from '@ionic/react';
import { businessOutline, checkmarkOutline, chevronDownOutline, closeOutline, searchOutline } from 'ionicons/icons';
import './schedule-customer-filter.css';

type Choice = { value: string; label: string };
type Props = { choices: Choice[]; value: string[]; onChange: (value: string[]) => void; testId: string };

export default function ScheduleCustomerFilter({ choices, value, onChange, testId }: Props) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [draft, setDraft] = useState<string[]>([]);
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const heading = useId();
  const selected = choices.find(choice => choice.value === value[0]);
  const summary = value.length === 0 ? 'Alle Kunden' : value.length === 1 ? selected?.label || '1 Kunde ausgewählt' : `${value.length} Kunden ausgewählt`;
  const options = choices.filter(choice => choice.label.toLocaleLowerCase('de-DE').includes(query.trim().toLocaleLowerCase('de-DE')));
  useEffect(() => {
    const node = dialog.current;
    if (open && node && !node.open) node.showModal();
    else if (!open && node?.open) node.close();
  }, [open]);
  function close() { setOpen(false); }
  function toggle(next: string) {
    setDraft(current => next === '' ? [] : current.includes(next) ? current.filter(id => id !== next) : [...current, next]);
  }
  function apply() { onChange(draft); close(); }
  return <div className="schedule-customer-filter">
    <button ref={trigger} type="button" className={'schedule-customer-trigger' + (value.length ? ' is-selected' : '')} data-testid={testId} aria-label="Kunden filtern" aria-haspopup="dialog" aria-expanded={open} onClick={() => { setQuery(''); setDraft([...value]); setOpen(true); }}>
      <IonIcon className="schedule-customer-icon" icon={businessOutline} aria-hidden="true"/>
      <span className="schedule-customer-caption">Kunden</span>
      <span className="schedule-customer-value">{summary}</span>
      <IonIcon className="schedule-customer-chevron" icon={chevronDownOutline} aria-hidden="true"/>
    </button>
    <dialog ref={dialog} className="schedule-customer-dialog" aria-labelledby={heading} onCancel={event => { event.preventDefault(); close(); }} onClose={() => { setOpen(false); trigger.current?.focus(); }} onClick={event => { if (event.target === event.currentTarget) close(); }}>
      <section className="schedule-customer-panel">
        <div className="schedule-customer-handle" aria-hidden="true"/>
        <header className="schedule-customer-header">
          <div><h2 id={heading}>Kunden filtern</h2><p>Einen oder mehrere Kunden auswählen</p></div>
          <button type="button" className="schedule-customer-close" aria-label="Schließen" onClick={close}><IonIcon icon={closeOutline}/></button>
        </header>
        <label className="schedule-customer-search"><IonIcon icon={searchOutline} aria-hidden="true"/><input type="search" aria-label="Kunden suchen" placeholder="Kunden suchen" value={query} onChange={event => setQuery(event.target.value)}/></label>
        <div className="schedule-customer-options" role="group" aria-label="Kunden auswählen">
          {[{value:'',label:'Alle Kunden'},...options].map(choice => {
            const checked = choice.value === '' ? draft.length === 0 : draft.includes(choice.value);
            return <button key={choice.value || 'all'} type="button" data-testid={'schedule-customer-option-' + (choice.value || 'all')} className={'schedule-customer-option' + (checked ? ' is-selected' : '')} aria-pressed={checked} onClick={() => toggle(choice.value)}>
              <span>{choice.label}</span><span className="schedule-customer-radio" aria-hidden="true">{checked && <IonIcon icon={checkmarkOutline}/>}</span>
            </button>;
          })}
          {options.length === 0 && <p className="schedule-customer-empty">Keine passenden Kunden</p>}
        </div>
        <footer className="schedule-customer-footer">
          <span aria-live="polite">{draft.length ? `${draft.length} ${draft.length === 1 ? 'Kunde' : 'Kunden'} ausgewählt` : 'Alle Kunden'}</span>
          <button type="button" className="schedule-customer-apply" onClick={apply}>Anwenden</button>
        </footer>
      </section>
    </dialog>
  </div>;
}
