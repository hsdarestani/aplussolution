import { describe, expect, it } from 'vitest';
import { attendanceMonthKey, indexAttendanceHistory } from '../Phase8MobileAttendance';

describe('attendance calendar months', () => {
  it.each([
    ['2026-08-31T21:59:59Z', '2026-08'],
    ['2026-08-31T22:00:00Z', '2026-09'],
    ['2026-09-01T06:00:00Z', '2026-09'],
    ['2026-09-30T21:59:59Z', '2026-09'],
    ['2026-09-30T22:00:00Z', '2026-10'],
    ['2026-11-30T22:59:59Z', '2026-11'],
    ['2026-11-30T23:00:00Z', '2026-12'],
    ['2026-12-31T23:00:00Z', '2027-01'],
    ['2028-02-29T22:59:59Z', '2028-02'],
    ['2028-02-29T23:00:00Z', '2028-03'],
    ['2026-09-01T00:00:00+02:00', '2026-09'],
  ])('assigns %s to %s', (value, expected) => {
    expect(attendanceMonthKey(value)).toBe(expected);
  });

  it('ignores malformed and missing dates', () => {
    expect(attendanceMonthKey('invalid')).toBe('');
    expect(attendanceMonthKey()).toBe('');
  });
});


describe('attendance history index', () => {
  it('keeps all rows and exact totals across Berlin month boundaries in a large archive', () => {
    const rows = Array.from({ length: 12000 }, (_, i) => ({
      id: String(i), worker: String(i % 120),
      clock_in: i % 2 ? '2026-11-30T23:00:00Z' : '2026-11-30T22:59:59Z',
      worked_minutes: i % 2 ? 300 : 450,
    }));
    const index = indexAttendanceHistory([...rows, { clock_in: 'invalid' }]);
    expect(index.earliest).toBe('2026-11');
    expect(index.months.size).toBe(2);
    expect(index.months.get('2026-11')?.entries).toEqual(rows.filter((_, i) => i % 2 === 0));
    expect(index.months.get('2026-12')?.entries).toEqual(rows.filter((_, i) => i % 2 === 1));
    expect(index.months.get('2026-11')?.minutes).toBe(6000 * 450);
    expect(index.months.get('2026-12')?.minutes).toBe(6000 * 300);
    expect(index.months.get('2026-11')?.workers.size).toBe(60);
    expect(index.months.get('2026-12')?.workers.size).toBe(60);
  });
  it('retains historic records, zero hours, and fallback duration calculation', () => {
    const entries = [
      { id: 'old', clock_in: '2021-01-02T10:00:00Z', worked_minutes: 0 },
      { id: 'fallback', clock_in: '2021-01-03T10:00:00Z', clock_out: '2021-01-03T11:30:00Z' },
    ];
    const result = indexAttendanceHistory(entries);
    expect(result.earliest).toBe('2021-01');
    expect(result.months.get('2021-01')).toEqual({ entries, minutes: 90, workers: new Set() });
    expect(indexAttendanceHistory([]).earliest).toBe('');
  });
});
