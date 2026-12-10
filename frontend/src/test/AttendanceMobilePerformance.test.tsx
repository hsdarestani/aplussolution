import React from 'react';
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import AttendanceV3 from '../AttendanceV3';
import Phase8MobileAttendance from '../Phase8MobileAttendance';
import { api, type User } from '../api';

vi.mock('../api', () => ({ api: vi.fn(), apiBlob: vi.fn() }));
vi.mock('../saveSchedulePdf', () => ({ saveSchedulePdf: vi.fn() }));
vi.mock('../ScheduleDatePicker', () => ({ default: () => null }));
vi.mock('@ionic/react', () => ({ IonIcon: () => null, IonSpinner: () => null }));
const entry = (id: string, name: string, clock_in: string, clock_out: string) => ({
  id, worker: id, worker_name: name, clock_in, clock_out, worked_minutes: 120,
});
const history = [
  entry('1', 'Alice November', '2026-11-30T20:00:00Z', '2026-11-30T22:00:00Z'),
  entry('2', 'Bob December', '2026-11-30T23:00:00Z', '2026-12-01T01:00:00Z'),
];
const data = { history, unapproved_entries: history };
const mockApi = vi.mocked(api);

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  mockApi.mockReset();
});

describe('mobile attendance interaction', () => {
  it('opens the exact approval and month/worker/entry after unrelated updates', async () => {
    mockApi.mockResolvedValue([]);
    render(<Phase8MobileAttendance data={data} showWorker isAdmin />);
    fireEvent.click(screen.getByRole('button', { name: /Bob December.*Prüfen/ }));
    expect(within(screen.getByTestId('phase8-attendance-approval')).getByText('Bob December')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Zurück' }));
    const november = screen.getByRole('button', { name: /1\. November.*2026/ });
    expect(november).toHaveTextContent('1 Einträge · 1 Mitarbeiter · 2,0 Std.');
    fireEvent.click(november);
    expect(screen.getByTestId('phase8-period-workers')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Alice November/ }));
    const sheet = screen.getByTestId('phase8-worker-timesheet');
    fireEvent.click(within(sheet).getByRole('button', { name: /21:00.*23:00/ }));
    expect(within(screen.getByTestId('phase8-entry-detail')).getByText('Alice November')).toBeInTheDocument();
    await act(async () => {});
  });

  it('does not install a one-second attendance timer on the mobile overview', async () => {
    vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: true })));
    vi.useFakeTimers();
    const interval = vi.spyOn(window, 'setInterval');
    mockApi.mockImplementation(async (path: string) => {
      if (path === 'attendance/exceptions/') return { unapproved_entries: history };
      if (path === 'attendance/history/') return { history, count: history.length };
      return [];
    });
    try {
      render(<AttendanceV3 user={{ role: 'admin' } as User} />);
      await act(async () => {});
      expect(screen.getByTestId('phase8-pay-periods')).toBeInTheDocument();
      expect(mockApi.mock.calls.filter(([path]) => path === 'attendance/history/')).toHaveLength(1);
      expect(interval.mock.calls.some(([, delay]) => delay === 1000)).toBe(false);
      const before = screen.getByRole('button', { name: /1\. November.*2026/ });
      act(() => { vi.advanceTimersByTime(5000); });
      expect(screen.getByRole('button', { name: /1\. November.*2026/ })).toBe(before);
      fireEvent.click(before);
      expect(screen.getByRole('button', { name: /Alice November/ })).toBeInTheDocument();
    } finally {
      interval.mockRestore();
    }
  });
});
