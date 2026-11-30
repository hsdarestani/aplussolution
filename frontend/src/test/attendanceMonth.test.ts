import { describe, expect, it } from 'vitest';
import { attendanceMonthKey } from '../Phase8MobileAttendance';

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
