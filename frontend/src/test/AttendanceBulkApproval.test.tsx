import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import AttendanceV3 from '../AttendanceV3';
import { api, type User } from '../api';

vi.mock('../api', () => ({ api: vi.fn(), apiBlob: vi.fn() }));
vi.mock('../Phase8MobileAttendance', () => ({ default: () => null }));
vi.mock('../saveSchedulePdf', () => ({ saveSchedulePdf: vi.fn() }));
vi.mock('@ionic/react', () => ({
  IonButton: ({ children, onClick, disabled }: any) => <button disabled={disabled} onClick={onClick}>{children}</button>,
  IonAlert: ({ isOpen, header, buttons, onDidDismiss }: any) => isOpen ? <div role="dialog">
    <h2>{header}</h2>
    {buttons.map((button: any) => <button key={button.text} onClick={() => { button.handler?.(); onDidDismiss?.(); }}>{button.text}</button>)}
  </div> : null,
  IonModal: ({ isOpen, children }: any) => isOpen ? <div>{children}</div> : null,
  IonInput: () => null, IonTextarea: () => null, IonBadge: ({ children }: any) => <span>{children}</span>,
  IonSpinner: () => null, IonToast: ({ isOpen, message }: any) => isOpen ? <div>{message}</div> : null,
}));

const rows = ['A', 'B', 'C'].map((id) => ({
  id, worker_name: 'Worker ' + id, clock_in: '2026-12-10T08:00:00Z',
  clock_out: '2026-12-10T14:00:00Z', worked_minutes: 360, break_minutes: 0,
}));
const user = { role: 'admin' } as User;
const mockApi = vi.mocked(api);

describe('Desktop attendance bulk approval', () => {
  let remaining: typeof rows;
  beforeEach(() => {
    remaining = [...rows];
    vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: false })));
    mockApi.mockReset();
    mockApi.mockImplementation(async (path: string) => {
      if (path === 'attendance/exceptions/') return { unapproved_entries: remaining, counts: { unapproved_entries: remaining.length, total: remaining.length } };
      if (path === 'time-off/') return [];
      if (path === 'time-entries/B/approve/') throw new Error('Review required');
      if (path === 'time-entries/A/approve/') { remaining = remaining.filter((row) => row.id !== 'A'); return {}; }
      throw new Error('Unexpected request: ' + path);
    });
  });
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
  it('selects visible rows, allows deselection and approves only selected rows without changing times', async () => {
    render(<AttendanceV3 user={user} />);
    const all = await screen.findByRole('checkbox', { name: 'Alle angezeigten auswählen' });
    const button = screen.getByRole('button', { name: 'Ausgewählte freigeben' });
    expect(button).toBeDisabled();
    fireEvent.click(all);
    expect(screen.getByText('3 ausgewählt')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox', { name: /Worker C/ }));
    expect(all).toBePartiallyChecked();
    fireEvent.click(button);
    fireEvent.click(screen.getByRole('button', { name: 'Abbrechen' }));
    expect(mockApi.mock.calls.filter(([path]) => path.includes('/approve/'))).toHaveLength(0);
    fireEvent.click(button);
    fireEvent.click(screen.getByRole('button', { name: 'Freigeben', exact: true }));
    await waitFor(() => expect(screen.getByText(/Review required/)).toBeInTheDocument());
    expect(mockApi.mock.calls.filter(([path]) => path.includes('/approve/'))).toEqual([
      ['time-entries/A/approve/', { method: 'POST', body: '{}' }],
      ['time-entries/B/approve/', { method: 'POST', body: '{}' }],
    ]);
    expect(screen.queryByText('Worker A')).not.toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: /Worker B/ })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: /Worker C/ })).not.toBeChecked();
    expect(screen.getAllByRole('button', { name: 'Prüfen & freigeben' })).toHaveLength(2);
  });
});
