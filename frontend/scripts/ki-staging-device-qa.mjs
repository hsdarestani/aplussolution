import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { _android as android, chromium } from 'playwright';

const email = 'ki-assistant.qa@example.test';
const password = (await readFile(process.env.QA_PASSWORD_FILE, 'utf8')).trim();
const androidPackage = 'de.aplussolution.staging';
const base = 'https://staging.app.aplus-solution.de';
const question = 'Wie viele Schichten und Arbeitstage hatte Dana Fixture vom 01.01.2026 bis zum 30.06.2026?';

async function verify(page, native, device) {
  page.setDefaultTimeout(30000);
  await page.locator('.login-card input').first().fill(email);
  await page.locator('.login-card input[type="password"]').fill(password);
  const loggedIn = page.waitForResponse(response => response.url().endsWith('/api/auth/login/'));
  await page.getByRole('button', { name: 'Anmelden', exact: true }).click();
  assert.equal((await loggedIn).status(), 200);
  const tab = page.getByRole('navigation', { name: 'Hauptnavigation' })
    .getByRole('button', { name: 'KI-Assistent', exact: true });
  await tab.click();
  const assistant = page.locator('.assistant-shell');
  await assistant.waitFor();
  const before = await assistant.evaluate(element => getComputedStyle(element).backgroundColor);
  if (!native) {
    await page.emulateMedia({ colorScheme: 'dark' });
    await page.waitForFunction(previous => getComputedStyle(document.querySelector('.assistant-shell')).backgroundColor !== previous, before);
  }
  let status;
  for (let attempt = 0; attempt < 12; attempt++) {
    const answer = page.waitForResponse(response => response.url().includes('/turns/') && response.request().method() === 'POST');
    await assistant.getByRole('textbox', { name: 'Frage' }).fill(question);
    await assistant.getByRole('button', { name: 'Frage senden' }).click();
    status = (await answer).status();
    if (status !== 409 && status !== 429) break;
    // Browser, API and device checks reuse the same synthetic administrator.
    await new Promise(resolve => setTimeout(resolve, 6000));
  }
  assert.equal(status, 200);
  for (const [term, result] of [['Geleistete Schichten', '3'], ['Arbeitstage', '2'], ['Nettozeit', '10 h 45 min']]) {
    const label = assistant.getByText(term, { exact: true });
    await label.waitFor();
    assert.equal(await label.locator('..').locator('dd').textContent(), result);
  }
  await assistant.getByText('Bericht exportieren').click();
  if (!native) {
    const downloaded = page.waitForEvent('download');
    await assistant.getByRole('button', { name: 'Herunterladen' }).click();
    assert.equal((await downloaded).suggestedFilename(), 'Aplus-Bericht.pdf');
  } else {
    const fileFetched = page.waitForResponse(response => response.url().includes('/evidence/?file=pdf'));
    await assistant.getByRole('button', { name: 'Herunterladen' }).click();
    assert.equal((await fileFetched).status(), 200);
    await page.waitForFunction(async () => {
      try {
        const file = await window.Capacitor.Plugins.Filesystem.stat({ directory: 'DOCUMENTS', path: 'Downloads/Aplus-Bericht.pdf' });
        return file.size > 0;
      } catch { return false; }
    });
    const shareFetched = page.waitForResponse(response => response.url().includes('/evidence/?file=pdf'));
    await assistant.getByRole('button', { name: 'Teilen' }).click();
    assert.equal((await shareFetched).status(), 200);
    let chooser = false;
    for (let attempt = 0; attempt < 12; attempt++) {
      const activities = (await device.shell('dumpsys activity activities')).toString();
      if (/ChooserActivity|IntentResolver/i.test(activities)) {
        chooser = true;
        break;
      }
      await new Promise(resolve => setTimeout(resolve, 1000));
    }
    assert.ok(chooser, 'Android system share dialog did not open');
    await device.shell('input keyevent 4');
  }
  console.log(native
    ? 'STAGING_ANDROID=PASS APK launch, login, bottom navigation, real model response and PDF saved locally and sharesheet opened'
    : 'STAGING_BROWSER=PASS login, responsive bottom navigation, light/dark, live model response and native browser PDF download');
}

if (process.argv.includes('--android')) {
  const [device] = await android.devices();
  assert.ok(device);
  try {
    await device.shell('am start -n de.aplussolution.staging/.MainActivity');
    const view = await device.webView({ pkg: androidPackage }, { timeout: 45000 });
    const page = await view.page();
    page.on('pageerror', error => console.log('Native JS error:', error.message));
    try {
      await page.goto('https://localhost/', { waitUntil: 'domcontentloaded' });
      await verify(page, true, device);
    } catch (error) {
      console.log('Native verification error:', error.message);
      console.log('Native WebView state:', new URL(page.url()).origin, await page.title().catch(() => 'closed'),
        (await page.locator('body').innerText({ timeout: 3000 }).catch(() => '')).slice(0, 500));
      const trace = (await device.shell('logcat -d -s Capacitor/Console:W chromium:W').catch(() => Buffer.from(''))).toString();
      console.log(trace.split('\n').filter(line => /Uncaught|ERR_|SyntaxError/i.test(line)).slice(-12).join('\n'));
      throw error;
    }
  } finally {
    await device.close();
  }
} else {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, colorScheme: 'light' });
    await page.goto(base);
    await verify(page, false);
  } finally {
    await browser.close();
  }
}
