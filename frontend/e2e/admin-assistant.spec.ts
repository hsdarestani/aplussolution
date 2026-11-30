import { expect, Page, test } from '@playwright/test';

const admin = {
  id: 'fixture-admin', email: 'admin@example.test', name: 'Alex Admin',
  first_name: 'Alex', last_name: 'Admin', role: 'admin', phone: '',
};
const conversation = { id: 'fixture-conversation', title: 'Neues Gespräch', updated_at: '2026-11-30T11:00:00Z' };
const evidence = { date: '2026-01-10', name: 'Samira Muster', start: '2026-01-10T09:00:00+01:00',
  end: '2026-01-10T13:00:00+01:00', role: 'SL', source: 'approved', net_minutes: 225 };
const query = 'Wie viele Schichten hat Samira gearbeitet?';

async function openApp(page: Page, role = 'admin', enabled = true) {
  let current = { ...conversation };
  let stored: Record<string, unknown>[] = [];
  let exists = false;
  await page.addInitScript(() => {
    localStorage.setItem('access', 'assistant-fixture-access');
    localStorage.setItem('refresh', 'assistant-fixture-refresh');
  });
  await page.route('**/api/**', async route => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname.replace(/^\/api\//, '');
    const method = request.method();
    const json = (payload: unknown, status = 200) => route.fulfill({
      status, contentType: 'application/json', body: JSON.stringify(payload),
    });
    if (path === 'auth/me/') return json({ ...admin, role });
    if (path === 'assistant/status/') return json({ enabled });
    if (path === 'assistant/conversations/' && method === 'GET') return json({ conversations: exists ? [current] : [] });
    if (path === 'assistant/conversations/' && method === 'POST') {
      exists = true;
      return json(current, 201);
    }
    if (path.endsWith('/evidence/')) {
      if (url.searchParams.get('file') === 'csv') {
        return route.fulfill({ status: 200, contentType: 'text/csv', body: 'Datum;Name\n2026-01-10;Samira Muster' });
      }
      return json({ rows: [evidence], count: 1, page_size: 50, as_of: '2026-11-30T11:05:00Z' });
    }
    if (path.endsWith('/turns/')) {
      const data = request.postDataJSON();
      const turn = {
        id: `server-${data.id}`, question: data.question || query, state: 'done', created_at: '2026-11-30T11:00:00Z',
        plan: { tool: 'employee_work', language: 'de', start: '2026-01-01', end: '2026-06-30', approval: 'verified' },
        result: {
          status: 'ok', source: 'TimeEntry', as_of: '2026-11-30T11:00:00Z', freshness: '2026-11-28T12:00:00Z',
          row_count: 4, total_count: 1, totals: [{ entity: 'fixture-worker', kind: 'worker', name: 'Samira Muster',
            worked_shifts: 2, working_days: 2, entries: 4, gross_minutes: 840, break_minutes: 30,
            net_minutes: 810, average_minutes: 405, unlinked_entries: 1 }], warnings: { pending: 1 },
        },
      };
      stored = [...stored, turn];
      return route.fulfill({ status: 200, contentType: 'application/x-ndjson', body:
        [{ event: 'progress', state: 'interpreting' }, { event: 'progress', state: 'reporting' }, { event: 'turn', turn }]
          .map(event => JSON.stringify(event)).join('\n') });
    }
    if (path.endsWith(`/${conversation.id}/`)) {
      if (method === 'PATCH') {
        current = { ...current, title: request.postDataJSON().title };
        return json(current);
      }
      if (method === 'DELETE') {
        exists = false;
        stored = [];
        return route.fulfill({ status: 204 });
      }
      return json({ ...current, turns: stored, has_more: false });
    }
    if (path.startsWith('admin/exceptions/')) return json({ summary: { critical: 0, warning: 0 }, results: [] });
    return json([]);
  });
  await page.goto('/');
}

test('mobile assistant retains tabs, shows evidence, and manages persistent history in dark mode', async ({ page }, info) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: 'dark' });
  await openApp(page);
  const nav = page.getByRole('navigation', { name: 'Hauptnavigation' });
  for (const name of ['Dashboard', 'Dienstplan', 'Zeiterfassung', 'KI-Assistent', 'Weitere Bereiche öffnen']) {
    await expect(nav.getByRole('button', { name, exact: true })).toBeVisible();
  }
  await nav.getByRole('button', { name: 'KI-Assistent' }).click();
  await expect(page.getByText('Was möchten Sie wissen?')).toBeVisible();
  const assistant = page.locator('.assistant-shell');
  await expect(assistant).toHaveCSS('background-color', 'rgb(21, 32, 53)');
  await assistant.getByRole('textbox', { name: 'Frage' }).fill(query);
  await assistant.getByRole('button', { name: 'Frage senden' }).click();
  await expect(assistant.getByText(query, { exact: true })).toHaveCount(1);
  await expect(assistant.getByText('Erfasste Arbeitszeit')).toBeVisible();
  await expect(assistant.getByText('TimeEntry', { exact: false })).toBeVisible();
  if (process.env.APLUS_ASSISTANT_SCREENSHOTS) await page.screenshot({ path: info.outputPath('Aplus_Assistant_Mobile_Dark.png'), animations: 'disabled' });
  await assistant.getByText('Nachweise (4)', { exact: true }).click();
  await expect(assistant.getByText('Aktueller Datenabruf', { exact: false })).toBeVisible();
  await expect(assistant.getByText('SL', { exact: true })).toBeVisible();
  await assistant.getByRole('button', { name: 'Umbenennen' }).click();
  await assistant.getByRole('textbox', { name: 'Gesprächstitel' }).fill('Halbjahr');
  await assistant.getByRole('button', { name: 'Speichern' }).click();
  await expect(assistant.getByText('Halbjahr')).toBeVisible();
  await assistant.getByRole('button', { name: 'Neu', exact: true }).click();
  await assistant.getByRole('button', { name: 'Verlauf' }).click();
  await assistant.getByRole('button', { name: /Halbjahr/ }).click();
  await expect(assistant.getByText(query, { exact: true })).toBeVisible();
  page.once('dialog', dialog => dialog.accept());
  await assistant.getByRole('button', { name: 'Löschen' }).click();
  await expect(assistant.getByText('Was möchten Sie wissen?')).toBeVisible();
});

test('desktop light assistant renders a report and downloads CSV', async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.emulateMedia({ colorScheme: 'light' });
  await openApp(page);
  await page.getByRole('button', { name: 'KI-Assistent', exact: true }).filter({ visible: true }).click();
  const assistant = page.locator('.assistant-shell');
  await expect(assistant).toHaveCSS('background-color', 'rgb(255, 255, 255)');
  await assistant.getByRole('textbox', { name: 'Frage' }).fill(query);
  await assistant.getByRole('button', { name: 'Frage senden' }).click();
  await expect(assistant.getByText('Geleistete Schichten', { exact: true })).toBeVisible();
  await expect(assistant.getByText('Arbeitstage', { exact: true })).toBeVisible();
  if (process.env.APLUS_ASSISTANT_SCREENSHOTS) await page.screenshot({ path: info.outputPath('Aplus_Assistant_Desktop_Light.png'), animations: 'disabled' });
  await assistant.getByText('Bericht exportieren').click();
  await assistant.getByLabel('Dateiformat').selectOption('csv');
  const downloading = page.waitForEvent('download');
  await assistant.getByRole('button', { name: 'Herunterladen' }).click();
  expect((await downloading).suggestedFilename()).toBe('Aplus-Bericht.csv');
});

test('worker and disabled management roles have no assistant navigation', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openApp(page, 'manager', false);
  await expect(page.getByRole('navigation', { name: 'Hauptnavigation' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'KI-Assistent', exact: true })).toHaveCount(0);
  await openApp(page, 'worker', false);
  await expect(page.getByRole('navigation', { name: 'Hauptnavigation' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'KI-Assistent', exact: true })).toHaveCount(0);
});

test('mobile composer stays above the keyboard and restores tabs afterwards', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openApp(page);
  const nav = page.getByRole('navigation', { name: 'Hauptnavigation' });
  await nav.getByRole('button', { name: 'KI-Assistent' }).click();
  const shell = page.locator('.assistant-shell');
  const field = shell.getByRole('textbox', { name: 'Frage' });
  const send = shell.getByRole('button', { name: 'Frage senden' });
  await expect(shell).toHaveAttribute('data-keyboard-open', 'false');
  await field.fill('Wie viele Stunden?');
  await page.evaluate(() => {
    const viewport = window.visualViewport!;
    Object.defineProperty(viewport, 'height', { configurable: true, value: 470 });
    viewport.dispatchEvent(new Event('resize'));
  });
  await expect(shell).toHaveAttribute('data-keyboard-open', 'true');
  await expect(nav).toBeHidden();
  for (const control of [field, send]) {
    const rect = await control.boundingBox();
    expect(rect).not.toBeNull();
    expect(rect!.y + rect!.height).toBeLessThan(470);
  }
  await expect(field).toHaveValue('Wie viele Stunden?');
  await field.blur();
  await page.evaluate(() => {
    const viewport = window.visualViewport!;
    Reflect.deleteProperty(viewport, 'height');
    viewport.dispatchEvent(new Event('resize'));
  });
  await expect(shell).toHaveAttribute('data-keyboard-open', 'false');
  await expect(nav).toBeVisible();
  const composer = (await send.boundingBox())!;
  expect(composer.y + composer.height).toBeLessThan((await nav.boundingBox())!.y);
});
