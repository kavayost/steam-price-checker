// Price relay for the Steam price checker. Runs as a Cloudflare Worker.
// Paste this whole file into the Worker's code editor and press Deploy.

// Websites that may use this relay from a browser.
const ALLOWED = ['https://kavayost.github.io'];

const STEAM = 'https://store.steampowered.com';
const RATES_URL = 'https://open.er-api.com/v6/latest/USD';

const PRICE_CACHE_MS = 6 * 60 * 60 * 1000;  // reuse a game's prices for 6 hours
const RATES_CACHE_MS = 12 * 60 * 60 * 1000;
const PARALLEL = 4;                         // requests to Steam at the same time

// One country per Steam price zone. Add or remove lines if Valve changes its zones.
const REGIONS = {
  US: 'United States', GB: 'United Kingdom', DE: 'Eurozone (Germany)', CH: 'Switzerland',
  PL: 'Poland', NO: 'Norway', UA: 'Ukraine', RU: 'Russia', KZ: 'Kazakhstan',
  JP: 'Japan', KR: 'South Korea', CN: 'China', TW: 'Taiwan', HK: 'Hong Kong',
  IN: 'India', ID: 'Indonesia', MY: 'Malaysia', PH: 'Philippines', SG: 'Singapore',
  TH: 'Thailand', VN: 'Vietnam', AU: 'Australia', NZ: 'New Zealand',
  CA: 'Canada', MX: 'Mexico', BR: 'Brazil', CL: 'Chile', CO: 'Colombia',
  PE: 'Peru', CR: 'Costa Rica', UY: 'Uruguay',
  ZA: 'South Africa', IL: 'Israel', AE: 'United Arab Emirates', SA: 'Saudi Arabia',
  KW: 'Kuwait', QA: 'Qatar',
  AR: 'Latin America, USD (Argentina)', TR: 'Middle East, USD (Turkey)',
  PK: 'South Asia, USD (Pakistan)', AZ: 'CIS, USD (Azerbaijan)',
};

class RateLimited extends Error {}

async function getJson(url) {
  const res = await fetch(url, { signal: AbortSignal.timeout(15000) });
  if (res.status === 429 || res.status === 403) throw new RateLimited();
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

let ratesCache = null;
async function getRates() {
  if (ratesCache && Date.now() - ratesCache.at < RATES_CACHE_MS) return ratesCache.rates;
  const data = await getJson(RATES_URL);
  if (!data.rates) throw new Error('No exchange rates returned');
  ratesCache = { at: Date.now(), rates: data.rates };
  return data.rates;
}

async function searchGames(term) {
  const q = new URLSearchParams({ term, l: 'english', cc: 'US' });
  const data = await getJson(`${STEAM}/api/storesearch/?${q}`);
  return (data.items || []).map(i => ({ id: i.id, name: i.name, image: i.tiny_image }));
}

async function loadPrices(appid) {
  const rates = await getRates();
  const queue = Object.keys(REGIONS);
  const rows = [];
  const unavailable = [];
  const failed = [];
  let limited = false;

  async function worker() {
    while (queue.length) {
      const cc = queue.shift();
      if (limited) { failed.push(REGIONS[cc]); continue; }
      try {
        const data = await getJson(
          `${STEAM}/api/appdetails?appids=${appid}&cc=${cc}&filters=price_overview`);
        const p = data?.[appid]?.success && data[appid].data?.price_overview;
        if (!p) { unavailable.push(REGIONS[cc]); continue; }
        const rate = rates[p.currency];
        if (!rate) { failed.push(REGIONS[cc]); continue; }
        rows.push({
          region: REGIONS[cc], currency: p.currency,
          // Steam leaves initial_formatted empty when there is no sale.
          original: p.initial_formatted || p.final_formatted,
          sale: p.discount_percent ? p.final_formatted : null,
          discount: p.discount_percent,
          // Steam sends prices multiplied by 100, whatever the currency.
          usd: p.final / 100 / rate,
          originalUsd: p.initial / 100 / rate,
        });
      } catch (err) {
        if (err instanceof RateLimited) limited = true;
        failed.push(REGIONS[cc]);
      }
    }
  }
  await Promise.all(Array.from({ length: PARALLEL }, worker));
  rows.sort((a, b) => a.usd - b.usd);

  return {
    rows, unavailable, failed, limited, eurRate: rates.EUR,
    // If every region shows one currency, Steam ignored the country we asked for.
    suspicious: rows.length > 10 && new Set(rows.map(r => r.currency)).size === 1,
    checkedAt: Date.now(),
  };
}

const priceCache = new Map();
async function getPrices(appid) {
  const hit = priceCache.get(appid);
  if (hit && Date.now() - hit.checkedAt < PRICE_CACHE_MS) return hit;
  const result = await loadPrices(appid);
  if (!result.failed.length) priceCache.set(appid, result);  // Don't keep incomplete results.
  return result;
}

export default {
  async fetch(req) {
    const origin = req.headers.get('Origin');
    const send = (code, data) => new Response(JSON.stringify(data), {
      status: code,
      headers: {
        'Content-Type': 'application/json',
        'Vary': 'Origin',
        ...(ALLOWED.includes(origin) && { 'Access-Control-Allow-Origin': origin }),
      },
    });
    if (origin && !ALLOWED.includes(origin)) return send(403, { error: 'Not allowed.' });
    try {
      const url = new URL(req.url);
      if (url.pathname === '/api/search') {
        const q = (url.searchParams.get('q') || '').trim().slice(0, 100);
        return q ? send(200, await searchGames(q)) : send(400, { error: 'Type a game name.' });
      }
      if (url.pathname === '/api/prices') {
        const id = url.searchParams.get('id') || '';
        return /^\d{1,10}$/.test(id) ? send(200, await getPrices(id)) : send(400, { error: 'Bad game id.' });
      }
      return send(404, { error: 'Not found' });
    } catch (err) {
      console.error(err);
      return send(502, { error: err instanceof RateLimited
        ? 'Steam is limiting requests. Try again in 5 minutes.'
        : 'Could not load the data. Try again in a moment.' });
    }
  },
};
