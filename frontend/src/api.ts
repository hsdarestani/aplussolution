import { Capacitor } from '@capacitor/core';
import { enrichLocationPayload, installLocationPicker } from './locationPicker';
import { installSignaturePad } from './signaturePad';

const PRODUCTION_API = 'https://app.aplus-solution.de/api';
const STAGING_API = 'https://staging.app.aplus-solution.de/api';
export const IS_STAGING_BUILD = import.meta.env.VITE_APP_ENV === 'staging';
const DEVELOPMENT_API = 'http://localhost:8000/api';
const DEFAULT_API = Capacitor.isNativePlatform() ? PRODUCTION_API : DEVELOPMENT_API;
const WEB_PRODUCTION_HOSTS = new Set(['app.aplus-solution.de', 'solution.smarbiz.sbs']);
const SAME_ORIGIN_WEB_API = typeof window !== 'undefined'
  && WEB_PRODUCTION_HOSTS.has(window.location.hostname)
  ? `${window.location.origin}/api`
  : '';
export const API = (
  IS_STAGING_BUILD ? STAGING_API :
  Capacitor.isNativePlatform()
    ? PRODUCTION_API
    : SAME_ORIGIN_WEB_API || import.meta.env.VITE_API_URL || DEFAULT_API
).replace(/\/$/, '');

installLocationPicker();
installSignaturePad();

export type User = {
  id: string;
  email: string;
  name: string;
  first_name: string;
  last_name: string;
  role: 'admin' | 'manager' | 'worker' | 'client';
  phone: string;
  avatar?: string;
};

const accessToken = () => localStorage.getItem('access') || '';
const refreshToken = () => localStorage.getItem('refresh') || '';
let refreshPromise: Promise<string | null> | null = null;

async function request(url: string, options: RequestInit): Promise<Response> {
  const method = String(options.method || 'GET').toUpperCase();
  const maxAttempts = ['GET', 'HEAD', 'OPTIONS'].includes(method) ? 2 : 1;
  let lastError: unknown;
  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    try {
      const response = await fetch(url, options);
      // Only signal possible origin outages; the guard independently checks
      // /health/ twice before showing a full-screen fallback. Normal API
      // errors, 401/403 and client connectivity do not revoke the session.
      if ([502, 503, 504, 520, 521, 522, 523, 524].includes(response.status)) {
        window.dispatchEvent(new Event('aplus-backend-possibly-unavailable'));
      }
      return response;
    } catch (error: any) {
      if (error?.name === 'AbortError') throw error;
      lastError = error;
      if (attempt + 1 < maxAttempts) await new Promise((resolve) => window.setTimeout(resolve, 800));
    }
  }
  window.dispatchEvent(new Event('aplus-backend-possibly-unavailable'));
  console.warn('A+ API network request failed', lastError);
  throw new Error('Der A+ Server ist momentan nicht erreichbar. Bitte kurz warten und erneut versuchen.');
}

function geoAttempt(options: PositionOptions): Promise<GeolocationPosition> {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation) {
      reject(new Error('GEO_UNAVAILABLE'));
      return;
    }
    navigator.geolocation.getCurrentPosition(resolve, reject, options);
  });
}

async function reliableCoordinates(): Promise<{ lat: number; lng: number }> {
  if (typeof navigator === 'undefined' || !navigator.geolocation) {
    throw new Error('Dieses Gerät unterstützt keine Standortbestimmung. Bitte GPS/Standortdienste verwenden.');
  }
  try {
    const position = await geoAttempt({ enableHighAccuracy: false, timeout: 8000, maximumAge: 300000 });
    return { lat: position.coords.latitude, lng: position.coords.longitude };
  } catch (first: any) {
    if (first?.code === 1) {
      throw new Error('Standortzugriff ist blockiert. Bitte für app.aplus-solution.de Standort erlauben und erneut versuchen.');
    }
  }
  try {
    const position = await geoAttempt({ enableHighAccuracy: true, timeout: 25000, maximumAge: 600000 });
    return { lat: position.coords.latitude, lng: position.coords.longitude };
  } catch (second: any) {
    if (second?.code === 1) {
      throw new Error('Standortzugriff ist blockiert. Bitte für app.aplus-solution.de Standort erlauben und erneut versuchen.');
    }
    throw new Error('Der aktuelle Standort konnte nicht bestimmt werden. Bitte GPS aktivieren, kurz ins Freie/Fensternähe gehen oder die Standortberechtigung prüfen.');
  }
}

async function refreshAccessToken(): Promise<string | null> {
  const refresh = refreshToken();
  if (!refresh) return null;
  if (!refreshPromise) {
    refreshPromise = (async () => {
      const response = await request(`${API}/auth/refresh/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh }),
      });

      // Only an explicit authentication rejection means the stored refresh token
      // is no longer usable. Network failures, rate limits and server errors are
      // transient and must keep the local session intact so a resumed native app
      // can recover as soon as connectivity is fully restored.
      if (!response.ok) {
        if ([400, 401, 403].includes(response.status)) return null;
        throw new Error(await parseError(response));
      }

      const data = await response.json();
      if (!data.access) return null;
      localStorage.setItem('access', data.access);
      if (data.refresh) localStorage.setItem('refresh', data.refresh);
      return data.access as string;
    })().finally(() => {
      refreshPromise = null;
    });
  }
  return refreshPromise;
}

function headers(options: RequestInit, tokenOverride?: string) {
  const isForm = typeof FormData !== 'undefined' && options.body instanceof FormData;
  const token = tokenOverride ?? accessToken();
  return {
    ...(isForm ? {} : { 'Content-Type': 'application/json' }),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(options.headers || {}),
  };
}

async function httpResponseError(response: Response): Promise<Error> {
  const error = new Error(await parseError(response)) as Error & { status: number };
  error.status = response.status;
  return error;
}

async function parseError(response: Response) {
  let message = `Anfrage fehlgeschlagen (${response.status}).`;
  try {
    const body = await response.json();
    message = body.detail || body.message || JSON.stringify(body);
  } catch {
    // Keep the generic localized message for non-JSON responses.
  }
  return message;
}

export async function clockLocationRequired(shiftId?: string | null): Promise<boolean> {
  if (!shiftId) return false;
  try {
    const shift: any = await api(`shifts/${shiftId}/`);
    if (typeof shift?.geofence_required === 'boolean') return shift.geofence_required;
    if (!shift?.location) return false;
    const location: any = await api(`locations/${shift.location}/`);
    return location?.latitude != null && location?.longitude != null;
  } catch {
    // If configuration cannot be read, fail closed: the backend remains the
    // authoritative geofence check and will reject missing coordinates when a
    // geofence is actually configured.
    return true;
  }
}

async function clockShiftId(normalizedPath: string, payload: any): Promise<string | undefined> {
  if (payload?.shift) return String(payload.shift);
  try {
    const attendance: any = await api('attendance/home/');
    if (normalizedPath === 'time-entries/clock_in/') return attendance?.eligible_shift?.id;
    return attendance?.active_entry?.shift;
  } catch {
    return undefined;
  }
}

async function prepareOptions(normalizedPath: string, options: RequestInit): Promise<RequestInit> {
  const method = String(options.method || 'GET').toUpperCase();
  if (method !== 'POST' || typeof options.body !== 'string') return options;

  if (normalizedPath === 'time-entries/clock_in/' || normalizedPath === 'time-entries/clock_out/') {
    let payload: any;
    try {
      payload = JSON.parse(options.body);
    } catch {
      payload = {};
    }

    const explicitlySkipLocation = payload.skip_location === true;
    delete payload.skip_location;
    const shiftId = await clockShiftId(normalizedPath, payload);
    const locationRequired = explicitlySkipLocation ? false : await clockLocationRequired(shiftId);

    if (!locationRequired) {
      // No GPS coordinates on the Einsatzort means no geofence exists. Do not
      // ask the device for its position and do not store incidental coordinates.
      delete payload.lat;
      delete payload.lng;
    } else if (payload.lat == null || payload.lng == null) {
      const coords = await reliableCoordinates();
      payload.lat = coords.lat;
      payload.lng = coords.lng;
    }
    return { ...options, body: JSON.stringify(payload) };
  }

  if (normalizedPath !== 'locations/') return options;
  let payload: any;
  try {
    payload = JSON.parse(options.body);
  } catch {
    return options;
  }
  const enriched = await enrichLocationPayload(payload);
  return {
    ...options,
    body: JSON.stringify(enriched),
  };
}

export async function apiResponse(path: string, options: RequestInit = {}, retry = true): Promise<Response> {
  const normalizedPath = path.replace(/^\//, '');
  const preparedOptions = await prepareOptions(normalizedPath, options);
  const response = await request(`${API}/${normalizedPath}`, {
    ...preparedOptions,
    headers: headers(preparedOptions),
  });
  if (response.status === 401 && retry && !normalizedPath.startsWith('auth/login') && !normalizedPath.startsWith('auth/refresh')) {
    const token = await refreshAccessToken();
    if (token) {
      const retried = await request(`${API}/${normalizedPath}`, { ...preparedOptions, headers: headers(preparedOptions, token) });
      if (retried.ok) return retried;
      throw await httpResponseError(retried);
    }
    localStorage.removeItem('access');
    localStorage.removeItem('refresh');
    window.dispatchEvent(new Event('auth-lost'));
  }
  if (!response.ok) throw await httpResponseError(response);
  return response;
}

export async function api<T = any>(path: string, options: RequestInit = {}, retry = true): Promise<T> {
  const response = await apiResponse(path, options, retry);
  return response.status === 204 ? ({} as T) : response.json();
}

function fallbackBlobFilename(path: string) {
  const [pathname, query = ''] = path.split('?', 2);
  if (pathname.replace(/^\//, '') === 'reports/schedule.pdf') {
    const params = new URLSearchParams(query);
    const formatDate = (value: string | null) => {
      const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(value || ''));
      return match ? `${match[3]}.${match[2]}.${match[1]}` : '';
    };
    const from = formatDate(params.get('date_from'));
    const to = formatDate(params.get('date_to'));
    if (from && to) return `Dienstplan_${from}_bis_${to}.pdf`;
    if (from) return `Dienstplan_ab_${from}.pdf`;
    return 'Dienstplan.pdf';
  }
  return 'Download.pdf';
}

function filenameFromDisposition(disposition: string, fallback: string) {
  const encoded = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(disposition)?.[1];
  if (encoded) {
    try {
      return decodeURIComponent(encoded.trim().replace(/^"|"$/g, ''));
    } catch {
      // An invalid filename* may still have an ASCII filename fallback.
    }
  }
  return /filename="?([^";]+)"?/i.exec(disposition)?.[1] || fallback;
}

export async function apiBlob(path: string, options: RequestInit = {}, retry = true): Promise<{ blob: Blob; filename: string }> {
  const normalizedPath = path.replace(/^\//, '');
  const fallbackFilename = fallbackBlobFilename(normalizedPath);
  const response = await request(`${API}/${normalizedPath}`, { ...options, headers: headers(options) });
  if (response.status === 401 && retry) {
    const token = await refreshAccessToken();
    if (token) {
      const retried = await request(`${API}/${normalizedPath}`, { ...options, headers: headers(options, token) });
      if (!retried.ok) throw await httpResponseError(retried);
      const disposition = retried.headers.get('content-disposition') || '';
      const filename = filenameFromDisposition(disposition, fallbackFilename);
      return { blob: await retried.blob(), filename };
    }
    localStorage.removeItem('access');
    localStorage.removeItem('refresh');
    window.dispatchEvent(new Event('auth-lost'));
  }
  if (!response.ok) throw new Error(await parseError(response));
  const disposition = response.headers.get('content-disposition') || '';
  const filename = filenameFromDisposition(disposition, fallbackFilename);
  return { blob: await response.blob(), filename };
}

export async function login(email: string, password: string) {
  const data: any = await api('auth/login/', {
    method: 'POST',
    body: JSON.stringify({ email: email.trim().toLowerCase(), password }),
  });
  localStorage.setItem('access', data.access);
  localStorage.setItem('refresh', data.refresh);
  return data.user as User;
}

function showOAuthError(message: string) {
  const existing = document.getElementById('oauth-error-banner');
  if (existing) existing.remove();
  const banner = document.createElement('div');
  banner.id = 'oauth-error-banner';
  banner.setAttribute('role', 'alert');
  banner.style.cssText = [
    'position:fixed',
    'z-index:2147483647',
    'left:16px',
    'right:16px',
    'top:16px',
    'max-width:720px',
    'margin:0 auto',
    'padding:14px 16px',
    'border-radius:12px',
    'background:#fff',
    'color:#8b1e1e',
    'border:1px solid #efb7b7',
    'box-shadow:0 12px 36px rgba(0,0,0,.18)',
    'font:600 14px/1.45 system-ui,-apple-system,sans-serif',
  ].join(';');
  banner.textContent = `Google/Apple Login: ${message}`;
  document.body.appendChild(banner);
}

export async function me() {
  try {
    const user = await api<User>('auth/me/');
    sessionStorage.removeItem('oauth-login-pending');
    return user;
  } catch (reason: any) {
    if (sessionStorage.getItem('oauth-login-pending')) {
      sessionStorage.removeItem('oauth-login-pending');
      window.setTimeout(() => showOAuthError(`OAuth completed, but portal session failed: ${reason?.message || 'Unknown error'}`), 0);
    }
    throw reason;
  }
}

// Do not send a user-controlled target URL. The backend already knows the canonical
// application callback URL. Keeping the OAuth start URL free of nested URLs also
// avoids edge/WAF false positives on the production domain.
export const socialUrl = (provider: 'google' | 'apple') => `${API}/auth/oauth/${provider}/start/`;

export function consumeOAuth() {
  const params = new URLSearchParams(location.search);
  const access = params.get('access');
  const refresh = params.get('refresh');
  const oauthError = params.get('oauth_error') || params.get('error');

  if (access && refresh) {
    localStorage.setItem('access', access);
    localStorage.setItem('refresh', refresh);
    sessionStorage.setItem('oauth-login-pending', '1');
    history.replaceState({}, '', '/');
    return true;
  }

  if (oauthError) {
    sessionStorage.removeItem('oauth-login-pending');
    history.replaceState({}, '', '/');
    window.setTimeout(() => showOAuthError(oauthError), 0);
  }
  return false;
}

export function logout() {
  localStorage.clear();
  sessionStorage.removeItem('oauth-login-pending');
  location.href = '/';
}
