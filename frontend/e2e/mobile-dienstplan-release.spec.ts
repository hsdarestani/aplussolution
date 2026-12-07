import { expect, test, type Page } from '@playwright/test';

async function mobileAdmin(page: Page) {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.clock.setFixedTime(new Date('2026-09-02T08:00:00Z'));
  await page.addInitScript(() => {
    localStorage.setItem('access', 'mobile-qa');
    Object.defineProperty(navigator, 'vibrate', { value: () => { (window as any).hapticTicks = ((window as any).hapticTicks || 0) + 1; return true; } });
  });
  const shifts = ['service', 'housekeeping', 'front_office'].map((group, index) => ({
    id: `shift-${index}`, client: 'client', client_name: 'Hotel Spenerhaus', location: 'location', location_name: 'Frankfurt',
    position: `position-${index}`, position_name: ['Servicekraft', 'Housekeeping', 'Front-Office'][index], schedule_groups: [group],
    starts_at: '2026-09-02T10:00:00+02:00', ends_at: '2026-09-02T16:00:00+02:00', status: 'published', required_count: 1,
    open_count: 0, filled_count: 1, slot_cards: [{ id: `slot-${index}`, status: 'claimed', worker: { id: 'tooba', name: 'Tooba Amjad' } }],
  }));
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname.replace('/api/', '');
    let json: any = [];
    if (path === 'auth/me/') json = { id: 'admin', role: 'admin', name: 'Admin', email: 'qa@example.test' };
    if (path === 'admin/mobile-schedule/') json = { shifts };
    if (path === 'admin/mobile-dashboard/') json = { open_shift_rows: [] };
    if (path === 'clients/') json = [{ id: 'client', name: 'Hotel Spenerhaus', active: true }];
    if (path === 'locations/') json = [{ id: 'location', client: 'client', name: 'Frankfurt', active: true }];
    if (path === 'positions/') json = shifts.map(s => ({ id: s.position, name: s.position_name, active: true }));
    if (path === 'workers/') json = ['Tooba Amjad', 'Musa Jamali', 'Akeel Zafar', 'Other Worker'].map((name, index) => ({
      id: ['tooba', 'musa', 'akeel', 'other'][index], active: true,
      schedule_groups: ['service', 'front_office', 'housekeeping'],
      user_detail: { name, email: `qa${index}@example.test` },
    }));
    if (path === 'shifts/' && route.request().method() === 'GET') json = shifts;
    if (route.request().method() === 'PATCH') json = { shift: shifts[0] };
    return route.fulfill({ json });
  });
  await page.goto('/?view=schedule');
  await expect(page.getByTestId('wiw-native-schedule').locator('.wiw-shift-card')).toHaveCount(3);
  return shifts;
}

test('mobile filtered daily and weekly hours always describe the same visible shifts', async ({ page }) => {
  await mobileAdmin(page);
  const schedule = page.getByTestId('wiw-native-schedule');
  const filters = schedule.locator('.wiw-group-filters');
  const cards = schedule.locator('.wiw-shift-card');
  const weekTotal = schedule.locator('.wiw-week-total strong');
  const dayTotal = schedule.locator('.wiw-day-section:has(.wiw-shift-card) header em');

  await expect(cards).toHaveCount(3);
  await expect(weekTotal).toHaveText('18');
  await expect(dayTotal).toContainText('18 Std.');

  await filters.getByRole('button', { name: 'Housekeeping', exact: true }).click();
  await expect(cards).toHaveCount(2);
  await expect(weekTotal).toHaveText('12');
  await expect(dayTotal).toContainText('12 Std.');

  await filters.getByRole('button', { name: 'Front Office', exact: true }).click();
  await expect(cards).toHaveCount(1);
  await expect(weekTotal).toHaveText('6');
  await expect(dayTotal).toContainText('6 Std.');

  await filters.getByRole('button', { name: 'Service', exact: true }).click();
  await expect(cards).toHaveCount(0);
  await expect(weekTotal).toHaveText('0');

  await filters.getByRole('button', { name: 'Housekeeping', exact: true }).click();
  await expect(cards).toHaveCount(1);
  await expect(weekTotal).toHaveText('6');
  await expect(dayTotal).toContainText('6 Std.');
});

test('mobile filters stay multi-select and worker reassignment replaces the current choice', async ({ page }) => {
  await mobileAdmin(page);
  const schedule = page.getByTestId('wiw-native-schedule');
  const filters = schedule.locator('.wiw-group-filters');
  await filters.getByRole('button', { name: 'Housekeeping', exact: true }).click();
  await expect(schedule.locator('.wiw-shift-card')).toHaveCount(2);
  await filters.getByRole('button', { name: 'Front Office', exact: true }).click();
  await expect(schedule.locator('.wiw-shift-card')).toHaveCount(1);
  await filters.getByRole('button', { name: 'Housekeeping', exact: true }).click();
  await expect(schedule.locator('.wiw-shift-card')).toHaveCount(2);
  await schedule.locator('.wiw-shift-card').filter({ hasText: 'SK' }).click();
  const form = page.getByTestId('wiw-shift-form');
  await form.locator('.wiw-form-row').filter({ hasText: /^Service$/ }).click();
  let sheet = form.locator('.wiw-choice-sheet');
  await sheet.getByRole('button', { name: 'Housekeeping', exact: true }).click();
  await sheet.getByRole('button', { name: 'Front Office', exact: true }).click();
  await expect(sheet.locator('button.selected')).toHaveCount(3);
  await sheet.getByRole('button', { name: 'Fertig' }).click();
  await expect(form.getByRole('button', { name: /Einsatzort anlegen/ })).toBeEnabled();
  await form.getByRole('button', { name: /Einsatzort anlegen/ }).click();
  await expect(page.locator('.wiw-location-create-sheet .wiw-client-context')).toContainText('Hotel Spenerhaus');
  await page.locator('.wiw-location-create-sheet header').getByRole('button', { name: 'Abbrechen' }).click();
  await form.getByRole('button', { name: /Mitarbeiter ändern/ }).click();
  sheet = form.locator('.wiw-choice-sheet');
  await expect(sheet.locator('div > button')).toHaveText(['Akeel Zafar', 'Musa Jamali', 'Other Worker', 'Tooba Amjad']);
  await sheet.getByRole('button', { name: 'Musa Jamali' }).click();
  await expect(form.locator('.wiw-choice-sheet')).toHaveCount(0);
  // The mobile save is now one atomic PATCH, not PATCH followed by a second POST.
  const saving = page.waitForRequest(request => request.url().endsWith('/shifts/shift-0/cards/slot-0/') && request.method() === 'PATCH');
  await form.getByRole('button', { name: 'Sichern', exact: true }).click();
  const requestBody = (await saving).postDataJSON();
  expect(requestBody.workers).toEqual(['musa']);
  expect(requestBody.publish_remaining).toBe(true);
  await expect(form).toHaveCount(0, { timeout: 2000 });
});

test('dense time wheel emits feedback and the persistent note editor stays usable', async ({ page }) => {
  await mobileAdmin(page);
  await page.getByRole('button', { name: 'Schicht anlegen', exact: true }).click();
  await page.getByRole('button', { name: /Manuell.*WIW-Formular öffnen/ }).click();
  const form = page.getByTestId('wiw-shift-form');
  await form.locator('.wiw-time-row-wrap .wiw-form-row').click();
  const wheel = page.getByTestId('wiw-time-wheel');
  const firstColumn = wheel.locator('.wiw-wheel-column').first();
  const next = firstColumn.locator('button.active + button');
  await expect(next).toHaveCSS('height', '32px');
  const selected = await next.textContent();
  await next.click();
  await expect(firstColumn.locator('button.active')).toHaveText(selected!);
  await expect.poll(() => page.evaluate(() => (window as any).hapticTicks || 0)).toBeGreaterThan(0);
  await form.locator('.wiw-time-row-wrap .wiw-form-row').click();
  await expect(wheel).toHaveCount(0);
  const note = form.getByLabel('Notiz');
  await note.fill('Testnotiz');
  await form.locator('.wiw-note-editor-toolbar').getByRole('button', { name: 'Fertig', exact: true }).click();
  await expect(note).toHaveValue('Testnotiz');
  await note.fill('Testnotiz aktualisiert');
  await expect(note).toHaveValue('Testnotiz aktualisiert');
  await form.getByRole('button', { name: 'Abbrechen', exact: true }).click();
  await page.locator('.wiw-pdf-button').click();
  const pdf = page.locator('.wiw-pdf-sheet');
  await pdf.getByRole('button', { name: 'Service', exact: true }).click();
  await pdf.getByRole('button', { name: 'Front Office', exact: true }).click();
  await pdf.getByRole('button', { name: 'Housekeeping', exact: true }).click();
  await expect(pdf.locator('.compact button.active')).toHaveCount(3);
});


test('shift date opens immediately in create and edit, and copied form slides into view', async ({ page }) => {
  await mobileAdmin(page);
  const cards = page.getByTestId('wiw-native-schedule').locator('.wiw-shift-card');
  await expect(cards.first()).not.toContainText('Hotel Spenerhaus');
  await expect(cards.first()).not.toContainText('Frankfurt');
  await expect(cards.first().getByTestId('shift-client-logo').locator('img')).toHaveAttribute('alt', 'Hotel Spenerhaus');
  await cards.first().click();
  const form = page.getByTestId('wiw-shift-form');
  await form.locator('[data-field="date"]').click();
  const calendar = page.getByRole('dialog', { name: 'Schichtdatum' });
  await expect(calendar).toBeVisible();
  await calendar.getByRole('button', { name: '2026-09-04', exact: true }).click();
  await expect(calendar).toHaveCount(0);
  await expect(form.locator('[data-field="date"]')).toContainText('04.');
  await form.getByRole('button', { name: 'Schicht kopieren', exact: true }).click();
  await expect(form).toContainText('Kopie bearbeiten');
  const frames = await form.evaluate(element => element.getAnimations().flatMap(animation =>
    (animation.effect as KeyframeEffect).getKeyframes().map(frame => String(frame.transform))));
  expect(frames).toContain('translateY(100%)');
  await form.getByRole('button', { name: 'Abbrechen', exact: true }).click();
  await page.getByRole('button', { name: 'Schicht anlegen', exact: true }).click();
  await page.getByRole('button', { name: /Manuell.*WIW-Formular öffnen/ }).click();
  await form.locator('[data-field="date"]').click();
  await expect(calendar).toBeVisible();
  await calendar.getByRole('button', { name: 'Nächster Monat', exact: true }).click();
  await calendar.getByRole('button', { name: '2026-10-05', exact: true }).click();
  await expect(form.locator('[data-field="date"]')).toContainText('05.');
  await expect(form.locator('[data-field="date"]')).toContainText('Okt');
});

test('PDF Fertig downloads the file and explicit All choices clear restrictive filters', async ({ page }) => {
  await mobileAdmin(page);
  await page.route('**/api/reports/schedule.pdf?*', route => route.fulfill({
    status: 200, contentType: 'application/pdf',
    headers: { 'content-disposition': 'attachment; filename="dienstplan.pdf"' },
    body: '%PDF-1.4\\n%%EOF',
  }));
  await page.locator('.wiw-pdf-button').click();
  const pdf = page.locator('.wiw-pdf-sheet');
  await pdf.getByRole('button', { name: 'Tooba Amjad', exact: true }).click();
  await pdf.getByRole('button', { name: 'Hotel Spenerhaus', exact: true }).click();
  await pdf.getByRole('button', { name: 'Alle Mitarbeiter', exact: true }).click();
  await pdf.getByRole('button', { name: 'Alle Kunden', exact: true }).click();
  await expect(pdf.getByRole('button', { name: 'Alle Mitarbeiter', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await pdf.getByRole('button', { name: 'PDF Enddatum', exact: true }).click();
  await page.getByRole('dialog', { name: 'PDF Zeitraum' }).getByRole('button', { name: '2026-09-09', exact: true }).click();
  const request = page.waitForRequest(r => r.url().includes('/reports/schedule.pdf?'));
  const download = page.waitForEvent('download');
  await pdf.getByRole('button', { name: 'Fertig', exact: true }).click();
  expect((await download).suggestedFilename()).toBe('dienstplan.pdf');
  const url = new URL((await request).url());
  expect(url.searchParams.has('workers')).toBe(false);
  expect(url.searchParams.has('clients')).toBe(false);
  expect(url.searchParams.get('date_to')).toBe('2026-09-09');
  await expect(pdf).toHaveCount(0);
});

test('PDF errors remain visible in the export dialog', async ({ page }) => {
  await mobileAdmin(page);
  await page.route('**/api/reports/schedule.pdf?*', route => route.fulfill({ status: 500, json: { detail: 'Export vorübergehend fehlgeschlagen' } }));
  await page.locator('.wiw-pdf-button').click();
  const pdf = page.locator('.wiw-pdf-sheet');
  await pdf.getByRole('button', { name: 'Fertig', exact: true }).click();
  await expect(pdf.getByRole('alert')).toHaveText('Export vorübergehend fehlgeschlagen');
  await expect(pdf.getByRole('button', { name: 'Fertig', exact: true })).toBeEnabled();
});


test('manual shift date wheel cannot silently turn 08–13 into a 29-hour shift', async ({ page }) => {
  await mobileAdmin(page);
  await page.getByRole('button', { name: 'Schicht anlegen', exact: true }).click();
  await page.getByRole('button', { name: /Manuell.*WIW-Formular öffnen/ }).click();
  const form = page.getByTestId('wiw-shift-form');
  await form.locator('.wiw-time-row-wrap .wiw-form-row').click();
  const wheel = page.getByTestId('wiw-time-wheel');
  const start = wheel.locator('.wiw-wheel-column').first();
  const end = wheel.locator('.wiw-wheel-column').last();

  // This sequence previously left the date as tomorrow after changing the
  // starting time from 20:00 to 08:00, saving an accidental 29h shift.
  await start.getByRole('button', { name: '20:00', exact: true }).click();
  await end.getByRole('button', { name: '13:00', exact: true }).click();
  await expect(form.locator('.wiw-time-row-wrap .wiw-form-row')).toContainText('Folgetag');
  await start.getByRole('button', { name: '08:00', exact: true }).click();
  await expect(form.locator('.wiw-time-row-wrap .wiw-form-row')).toContainText('08:00 – 13:00');
  await expect(form.locator('.wiw-time-row-wrap .wiw-form-row')).not.toContainText('Folgetag');
  await form.getByRole('button', { name: 'Abbrechen', exact: true }).click();
});

test('new manual shifts start with editable 12:00 to 18:00, without changing existing shift times', async ({ page }) => {
  await mobileAdmin(page);
  const cards = page.getByTestId('wiw-native-schedule').locator('.wiw-shift-card');
  await cards.first().click();
  const form = page.getByTestId('wiw-shift-form');
  await expect(form.locator('.wiw-time-row-wrap .wiw-form-row')).toContainText('10:00 – 16:00');
  await form.getByRole('button', { name: 'Abbrechen', exact: true }).click();

  await page.getByRole('button', { name: 'Schicht anlegen', exact: true }).click();
  await page.getByRole('button', { name: /Manuell.*WIW-Formular öffnen/ }).click();
  await expect(form.locator('.wiw-time-row-wrap .wiw-form-row')).toContainText('12:00 – 18:00');
  await form.locator('.wiw-time-row-wrap .wiw-form-row').click();
  const wheel = page.getByTestId('wiw-time-wheel');
  const start = wheel.locator('.wiw-wheel-column').first();
  const end = wheel.locator('.wiw-wheel-column').last();
  await expect(start.getByRole('button', { name: '12:00', exact: true })).toHaveClass(/active/);
  await expect(end.getByRole('button', { name: '18:00', exact: true })).toHaveClass(/active/);
  await start.getByRole('button', { name: '11:00', exact: true }).click();
  await end.getByRole('button', { name: '17:00', exact: true }).click();
  await expect(form.locator('.wiw-time-row-wrap .wiw-form-row')).toContainText('11:00 – 17:00');
  await form.getByRole('button', { name: 'Abbrechen', exact: true }).click();

  await page.getByRole('button', { name: 'Schicht anlegen', exact: true }).click();
  await page.getByRole('button', { name: /Manuell.*WIW-Formular öffnen/ }).click();
  await expect(form.locator('.wiw-time-row-wrap .wiw-form-row')).toContainText('12:00 – 18:00');
  await form.getByRole('button', { name: 'Abbrechen', exact: true }).click();
});


test('client logo is centered relative to the entire shift card, not the gaps between text columns', async ({ page }) => {
  await mobileAdmin(page);
  const card = page.getByTestId('wiw-native-schedule').locator('.wiw-shift-card').first();
  const logo = card.getByTestId('shift-client-logo');
  await expect(logo).toBeVisible();
  const alignment = await card.evaluate((element) => {
    const cardRect = element.getBoundingClientRect();
    const logoRect = element.querySelector('.wiw-client-logo')!.getBoundingClientRect();
    return {
      deltaX: Math.abs((cardRect.left + cardRect.width / 2) - (logoRect.left + logoRect.width / 2)),
      deltaY: Math.abs((cardRect.top + cardRect.height / 2) - (logoRect.top + logoRect.height / 2)),
    };
  });
  expect(alignment.deltaX).toBeLessThan(2);
  expect(alignment.deltaY).toBeLessThan(2);
  await expect(logo).toHaveCSS('position', 'absolute');
});


test('mobile shift save closes within two seconds even when PATCH response is delayed after DB commit', async ({ page }) => {
  const shifts = await mobileAdmin(page);
  let patchCount = 0;
  await page.route('**/api/shifts/shift-0/', async route => {
    await route.fulfill({ json: shifts[0] });
  });
  await page.route('**/api/shifts/shift-0/cards/slot-0/', async route => {
    patchCount += 1;
    const payload = route.request().postDataJSON();
    expect(payload.workers).toEqual(['musa']);
    shifts[0].slot_cards[0].worker = { id: 'musa', name: 'Musa Jamali' };
    shifts[0].assigned_workers = [{ id: 'musa', name: 'Musa Jamali' }];
    // Simulate a committed database write whose PATCH response is still in flight.
    await new Promise(resolve => setTimeout(resolve, 5000));
    await route.fulfill({ json: { shift: shifts[0] } }).catch(() => undefined);
  });
  const schedule = page.getByTestId('wiw-native-schedule');
  await schedule.locator('.wiw-shift-card').filter({ hasText: 'SK' }).click();
  const form = page.getByTestId('wiw-shift-form');
  await form.getByRole('button', { name: /Mitarbeiter ändern/ }).click();
  await form.locator('.wiw-choice-sheet').getByRole('button', { name: 'Musa Jamali' }).click();
  await expect(form.locator('.wiw-choice-sheet')).toHaveCount(0);
  await form.getByRole('button', { name: 'Sichern', exact: true }).click();
  await expect(form).toHaveCount(0, { timeout: 1900 });
  expect(patchCount).toBe(1);
});

test('save errors appear above the native editor rather than under the bottom bar', async ({ page }) => {
  await mobileAdmin(page);
  await page.route('**/api/shifts/shift-0/cards/slot-0/', route => route.fulfill({
    status: 400,
    json: { detail: 'Mitarbeiter hat in diesem Zeitraum bereits eine andere Schicht.' },
  }));
  const schedule = page.getByTestId('wiw-native-schedule');
  await schedule.locator('.wiw-shift-card').filter({ hasText: 'SK' }).click();
  const form = page.getByTestId('wiw-shift-form');
  await form.getByRole('button', { name: 'Sichern', exact: true }).click();
  const notice = page.getByTestId('wiw-shift-notice');
  await expect(form).toBeVisible();
  await expect(notice).toBeVisible();
  await expect(notice).toContainText('andere Schicht');
  await expect(notice).toHaveClass(/wiw-toast-over-form/);
  const visibleAndOnTop = await notice.evaluate(element => {
    const rect = element.getBoundingClientRect();
    const foreground = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
    return rect.top > 50 && rect.top < window.innerHeight / 3
      && rect.bottom < window.innerHeight
      && (foreground === element || element.contains(foreground));
  });
  expect(visibleAndOnTop).toBe(true);
  await notice.click();
  await expect(notice).toHaveCount(0);
});


for (const colorScheme of ['light', 'dark'] as const) {
  test(`customer filter follows the app appearance with device ${colorScheme} mode`, async ({ page }) => {
    await page.emulateMedia({ colorScheme });
    await mobileAdmin(page);
    await expect(page.locator('html')).toHaveAttribute('data-aplus-appearance', 'light');
    const trigger = page.getByTestId('wiw-client-filter');
    await trigger.click();
    const dialog = page.getByRole('dialog', { name: 'Kunden filtern' });
    await expect(dialog).toBeVisible();
    await expect(dialog).toHaveCSS('background-color', 'rgb(255, 255, 255)');
    await expect(dialog.getByRole('heading', { name: 'Kunden filtern' })).toHaveCSS('color', 'rgb(23, 47, 67)');
    const customer = dialog.getByTestId('schedule-customer-option-client');
    await expect(customer).toBeVisible();
    await expect(customer).toHaveCSS('color', 'rgb(23, 47, 67)');
    await dialog.getByRole('searchbox', { name: 'Kunden suchen' }).fill('Spenerhaus');
    await customer.click();
    await expect(customer).toHaveAttribute('aria-pressed', 'true');
    await expect(customer).toHaveCSS('background-color', 'rgb(237, 245, 238)');
    await dialog.getByRole('button', { name: 'Anwenden' }).click();
    await expect(dialog).not.toBeVisible();
    await expect(trigger).toContainText('Hotel Spenerhaus');
  });
}
