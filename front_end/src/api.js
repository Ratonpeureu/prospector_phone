const KEY = 'pd_config';

export const getCfg = () => {
  try { return { baseUrl: '', apiKey: '', ...JSON.parse(localStorage.getItem(KEY) || '{}') }; }
  catch { return { baseUrl: '', apiKey: '' }; }
};
export const setCfg = (c) => localStorage.setItem(KEY, JSON.stringify(c));

export class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

const detail = (d) =>
  Array.isArray(d)
    ? d.map((e) => `${(e.loc || []).filter((x) => x !== 'body').join('.')} : ${e.msg}`).join(' • ')
    : typeof d === 'string' ? d : JSON.stringify(d);

async function req(path, { method = 'GET', body, params, raw } = {}) {
  const { baseUrl, apiKey } = getCfg();
  let url = (baseUrl || '').replace(/\/$/, '') + path;
  if (params) {
    const sp = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') sp.append(k, v);
    });
    const q = sp.toString();
    if (q) url += '?' + q;
  }
  let res;
  try {
    res = await fetch(url, {
      method,
      headers: { 'Content-Type': 'application/json', 'X-Api-Key': apiKey },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, 'API injoignable. Vérifiez l’URL dans Configuration.');
  }
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = detail((await res.json()).detail); } catch { /* ignore */ }
    throw new ApiError(res.status, msg);
  }
  return raw ? res : res.json();
}

export const api = {
  health: () => req('/health'),
  stats: () => req('/v1/stats'),
  sources: () => req('/v1/searches/sources/all'),

  searches: () => req('/v1/searches'),
  search: (id) => req(`/v1/searches/${id}`),
  createSearch: (b) => req('/v1/searches', { method: 'POST', body: b }),
  preview: (b) => req('/v1/searches/preview', { method: 'POST', body: b }),
  cancel: (id) => req(`/v1/searches/${id}/cancel`, { method: 'POST' }),
  validateJob: (id) => req(`/v1/searches/${id}/validate`, { method: 'POST' }),
  cascade: (id) => req(`/v1/searches/${id}/cascade`, { method: 'POST' }),

  prospects: (p) => req('/v1/prospects', { params: p }),
  prospect: (id) => req(`/v1/prospects/${id}`),
  enrich: (id) => req(`/v1/prospects/${id}/enrich`, { method: 'POST' }),
  ban: (id) => req(`/v1/prospects/${id}/ban`, { method: 'POST' }),

  normalize: (numbers) => req('/v1/phones/normalize', { method: 'POST', body: { numbers } }),
  validatePhones: (numbers) => req('/v1/phones/validate', { method: 'POST', body: { numbers } }),

  exports: () => req('/v1/exports'),
  createExport: (b) => req('/v1/exports', { method: 'POST', body: b }),
  downloadExport: async (id) => {
    const res = await req(`/v1/exports/${id}/download`, { raw: true });
    const blob = await res.blob();
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `export-${id}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  },

  suppress: (e164, reason = 'manual') => req('/v1/suppressions', { method: 'POST', body: { e164, reason } }),
  logCall: (e164, outcome) => req('/v1/calls', { method: 'POST', body: { e164, outcome } }),

  config: () => req('/v1/config'),
  saveConfig: (values) => req('/v1/config', { method: 'PUT', body: { values } }),
};