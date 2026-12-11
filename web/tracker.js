// Resurrection Tracker – Logik fuer den Browser. Portierung von classify.py/gecko.py/card.py.
// Tage werden als ganze UTC-Tage seit 1970 gerechnet (dayNum).
(function (root) {
  "use strict";

  const PARAMS = {
    min_age_days: 30, baseline_days: 14, baseline_gap_days: 1, min_baseline_days: 7,
    dead_volume_usd: 1000, spike_volume_usd: 10000, spike_multiple: 10, min_liquidity_usd: 5000,
    comeback_baseline_max_usd: 10000, comeback_volume_usd: 50000, comeback_multiple: 20,
    coma_drop: 0.10, coma_max_volume_usd: 10000, wash_ratio: 30, few_buyers: 50,
    recent_event_days: 7, event_cooldown_days: 14, api_window_days: 185, min_dead_days: 14,
  };

  const DAY = 86400000;
  const dayNum = (iso) => (iso ? Math.floor(Date.parse(iso.length <= 10 ? iso + "T00:00:00Z" : iso) / DAY) : null);
  const isoDay = (n) => new Date(n * DAY).toISOString().slice(0, 10);

  function median(a) {
    const s = a.slice().sort((x, y) => x - y), m = s.length >> 1;
    return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
  }
  const vol = (daily, d) => daily.get(d) || 0;

  function baseline(daily, lastDay, n, firstDay, minDays) {
    const days = [];
    for (let i = 0; i < n; i++) { const d = lastDay - i; if (firstDay == null || d >= firstDay) days.push(d); }
    if (days.length < minDays) return null;
    return median(days.map((d) => vol(daily, d)));
  }

  function quiet(daily, d, threshold, start) {
    if (vol(daily, d) < threshold) return true;
    const days = [];
    for (let k = -3; k <= 3; k++) if (start == null || d + k >= start) days.push(d + k);
    return days.length >= 4 && median(days.map((x) => vol(daily, x))) < threshold;
  }

  function deadStreak(daily, day, threshold, start, maxRamp = 3) {
    let d = day - 1, ramp = 0, n = 0;
    while (ramp < maxRamp && (start == null || d >= start) && vol(daily, d) >= threshold) { d--; ramp++; }
    while ((start == null || d >= start) && quiet(daily, d, threshold, start)) { n++; d--; if (n > 5000) break; }
    return [n, start != null && d < start && n > 0];
  }

  function unloadedPoolsBefore(s, day) {
    return s.pools.filter((p) => !p.loaded && p.created && dayNum(p.created) < day).length;
  }

  function historyStart(s, P) {
    if (s.created == null) return null;
    const created = s.created;
    const loaded = s.pools.filter((p) => p.loaded);
    if (!loaded.length) return created;
    const win = s.today - P.api_window_days;
    let best = created;
    for (const p of loaded) {
      const pc = p.created ? dayNum(p.created) : created;
      const fc = p.first_candle ? dayNum(p.first_candle) : null;
      if (pc >= win) continue;
      best = Math.max(best, fc != null && fc < win ? pc : Math.min(fc != null ? fc : win + 7, win + 7));
    }
    return best;
  }

  function findEvents(s, P) {
    if (!s.daily.size || s.created == null) return [];
    const hs = historyStart(s, P);
    const last = s.today - 1;
    let d = Math.max(s.created + P.min_age_days, hs + P.min_baseline_days);
    const ev = [];
    while (d <= last) {
      const v = vol(s.daily, d);
      if (v >= P.spike_volume_usd) {
        const base = baseline(s.daily, d - 1, P.baseline_days, hs, P.min_baseline_days);
        if (base != null && base < P.dead_volume_usd && v >= P.spike_multiple * Math.max(base, 1)) {
          const [streak, capped] = deadStreak(s.daily, d, P.dead_volume_usd, hs);
          if (streak >= P.min_dead_days) {
            ev.push({ day: d, volume_usd: v, baseline_usd: base, dead_streak_days: streak,
                      complete_history: unloadedPoolsBefore(s, d) === 0, streak_capped: capped });
            d += P.event_cooldown_days;
            continue;
          }
        }
      }
      d++;
    }
    return ev;
  }

  function classify(s, P = PARAMS) {
    const r = { mint: s.mint, symbol: s.symbol || s.mint.slice(0, 6), status: "UNKNOWN", age_days: null,
                baseline_usd: null, volume_24h: null, multiple: null, liquidity_usd: null,
                dead_streak_days: null, dead_streak_capped: false, last_event: null, events: [],
                warnings: [], reasons: [] };
    if (s.created == null || s.volume_24h == null) { r.reasons.push("no pool or volume data"); return r; }
    const today = s.today;
    r.age_days = today - s.created;
    const first = historyStart(s, P);
    r.volume_24h = s.volume_24h;
    r.liquidity_usd = s.liquidity_usd;
    const lastBase = today - 1 - P.baseline_gap_days;
    r.baseline_usd = baseline(s.daily, lastBase, P.baseline_days, first, P.min_baseline_days);
    const baseRatio = Math.max(r.baseline_usd || 0, 1);
    r.multiple = Math.round((s.volume_24h / baseRatio) * 10) / 10;
    r.events = findEvents(s, P);
    r.last_event = r.events.length ? r.events[r.events.length - 1] : null;
    const old = r.age_days >= P.min_age_days;
    const streak = (day, ramp = 3) => { [r.dead_streak_days, r.dead_streak_capped] = deadStreak(s.daily, day, P.dead_volume_usd, first, ramp); };

    if (old && s.liquidity_usd && s.volume_24h / Math.max(s.liquidity_usd, 1) > P.wash_ratio)
      r.warnings.push(`volume is ${Math.round(s.volume_24h / s.liquidity_usd)}x liquidity: possible wash trading`);
    if (s.buyers_24h != null && s.volume_24h >= P.spike_volume_usd && s.buyers_24h < P.few_buyers)
      r.warnings.push(`only ${s.buyers_24h} buyers in 24h`);
    const liquid = s.liquidity_usd == null || s.liquidity_usd >= P.min_liquidity_usd;
    const hidden = unloadedPoolsBefore(s, lastBase);
    const deadBase = r.baseline_usd != null && r.baseline_usd < P.dead_volume_usd;
    const recent = r.last_event && today - r.last_event.day <= P.recent_event_days;

    if (old && deadBase && s.volume_24h >= P.spike_volume_usd && s.volume_24h >= P.spike_multiple * baseRatio && liquid) {
      const [ds, cap] = recent ? [r.last_event.dead_streak_days, r.last_event.streak_capped] : deadStreak(s.daily, today, P.dead_volume_usd, first);
      if (ds >= P.min_dead_days) {
        r.status = "RESURRECTED"; r.dead_streak_days = ds; r.dead_streak_capped = cap;
        if (hidden) r.warnings.push("dead period not fully verified");
        return r;
      }
    }
    if (old && recent && s.volume_24h >= P.dead_volume_usd && liquid) {
      r.status = "RESURRECTED";
      r.dead_streak_days = r.last_event.dead_streak_days; r.dead_streak_capped = r.last_event.streak_capped;
      if (!r.last_event.complete_history) r.warnings.push("dead period not fully verified");
      return r;
    }
    if (old && r.baseline_usd != null && r.baseline_usd < P.comeback_baseline_max_usd &&
        s.volume_24h >= P.comeback_volume_usd && s.volume_24h >= P.comeback_multiple * baseRatio && liquid) {
      r.status = "COMEBACK"; return r;
    }
    if (old && deadBase && s.volume_24h >= P.dead_volume_usd) {
      r.status = "TWITCHING"; streak(today);
      if (hidden) r.warnings.push("dead period not fully verified");
      return r;
    }
    if (s.volume_24h < P.dead_volume_usd && (r.baseline_usd == null || r.baseline_usd < P.dead_volume_usd)) {
      r.status = "BURIED"; streak(today, 0);
      if (hidden) r.warnings.push("dead period not fully verified");
      return r;
    }
    if (!old) { r.status = "NEW"; return r; }
    let peak30 = 0;
    for (let i = 1; i <= 30; i++) peak30 = Math.max(peak30, vol(s.daily, today - i));
    if (s.volume_24h < P.coma_max_volume_usd && peak30 > 0 && s.volume_24h < P.coma_drop * peak30) { r.status = "COMA"; return r; }
    r.status = "ALIVE";
    return r;
  }

  // Snapshot aus dem JSON-Format von snapshot_to_json (Python) oder aus fetchSnapshot
  function snapshotFromJson(d) {
    const daily = new Map();
    for (const [k, v] of Object.entries(d.daily || {})) daily.set(dayNum(k), +v);
    return { mint: d.mint, symbol: d.symbol || "", name: d.name || "", created: d.created ? dayNum(d.created) : null,
             daily, volume_24h: d.volume_24h, liquidity_usd: d.liquidity_usd, buyers_24h: d.buyers_24h,
             today: dayNum(d.as_of), pools: d.pools || [] };
  }

  // --- Live-Abfrage im Browser (GeckoTerminal, kostenlos, ohne Key) -------------------------
  const API = "https://api.geckoterminal.com/api/v2/networks/solana";
  const f = (x) => (x == null || x === "" ? null : +x);
  async function getJson(url) {
    const res = await fetch(url, { headers: { Accept: "application/json;version=20230302" } });
    if (res.status === 404) return null;
    if (res.status === 429) throw new Error("RATE_LIMIT");
    if (!res.ok) throw new Error("HTTP " + res.status);
    return res.json();
  }

  async function fetchSnapshot(mint, onStep = () => {}) {
    const now = new Date();
    const snap = { mint, symbol: "", name: "", created: null, daily: {}, volume_24h: null, liquidity_usd: null,
                   buyers_24h: null, as_of: now.toISOString(), pools: [] };
    onStep("pools");
    const body = await getJson(`${API}/tokens/${mint}/pools?page=1&include=base_token,dex`);
    if (!body || !body.data || !body.data.length) return snapshotFromJson(snap);
    const tid = "solana_" + mint;
    for (const inc of body.included || []) if (inc.id === tid) { snap.symbol = inc.attributes.symbol || ""; snap.name = inc.attributes.name || ""; }
    const pools = body.data.filter((p) => p.relationships?.base_token?.data?.id === tid);
    if (!pools.length) return snapshotFromJson(snap);
    const a = (p) => p.attributes;
    const v24 = (p) => f(a(p).volume_usd?.h24) || 0;
    const res = (p) => f(a(p).reserve_in_usd) || 0;
    snap.created = pools.map((p) => a(p).pool_created_at).filter(Boolean).sort()[0] || null;
    snap.volume_24h = pools.reduce((s, p) => s + v24(p), 0);
    snap.liquidity_usd = pools.reduce((s, p) => s + res(p), 0);
    const buyers = pools.map((p) => a(p).transactions?.h24?.buyers).filter((b) => Number.isInteger(b));
    snap.buyers_24h = buyers.length ? buyers.reduce((x, y) => x + y, 0) : null;
    const byVol = pools.slice().sort((x, y) => v24(y) - v24(x));
    const byLiq = pools.slice().sort((x, y) => res(y) - res(x));
    const byAge = pools.slice().sort((x, y) => (a(x).pool_created_at || "9").localeCompare(a(y).pool_created_at || "9"));
    const chosen = [];
    for (const p of [byVol[0], byAge[0], byLiq[0], byLiq[1], byVol[1]]) if (p && !chosen.includes(a(p).address)) chosen.push(a(p).address);
    chosen.splice(3);
    snap.pools = pools.map((p) => ({ address: a(p).address, created: a(p).pool_created_at, vol24: v24(p), reserve: res(p),
                                      loaded: chosen.includes(a(p).address) }));
    const today = Math.floor(now.getTime() / DAY);
    let i = 0;
    for (const addr of chosen) {
      onStep("history " + ++i + "/" + chosen.length);
      const o = await getJson(`${API}/pools/${addr}/ohlcv/day?aggregate=1&limit=1000&currency=usd&token=base`);
      const rows = o?.data?.attributes?.ohlcv_list || [];
      if (rows.length) {
        const meta = snap.pools.find((x) => x.address === addr);
        meta.first_candle = isoDay(Math.floor(Math.min(...rows.map((r) => r[0])) / 86400));
      }
      for (const row of rows) {
        const d = Math.floor(row[0] / 86400);
        if (d >= today) continue;
        const k = isoDay(d);
        snap.daily[k] = (snap.daily[k] || 0) + (f(row[5]) || 0);
      }
    }
    return snapshotFromJson(snap);
  }

  // --- Karte (wie card.py) ------------------------------------------------------------------
  const COLORS = { RESURRECTED: "#39ff88", COMEBACK: "#ffd23f", TWITCHING: "#c6ff4d", ALIVE: "#4fc3f7",
                   COMA: "#ff8a3d", BURIED: "#8a8f98", NEW: "#b388ff", UNKNOWN: "#8a8f98" };
  const HEADLINE = { RESURRECTED: "RESURRECTED", COMEBACK: "COMEBACK", TWITCHING: "IT'S TWITCHING", ALIVE: "STILL ALIVE",
                     COMA: "IN A COMA", BURIED: "BURIED", NEW: "TOO YOUNG TO DIE", UNKNOWN: "NO PULSE DATA" };
  function usd(x) {
    if (x == null) return "n/a";
    for (const [div, suf] of [[1e9, "B"], [1e6, "M"], [1e3, "K"]]) if (Math.abs(x) >= div) return "$" + (x / div).toFixed(1) + suf;
    return "$" + Math.round(x).toLocaleString("en-US");
  }
  const esc = (t) => String(t).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  function cardLines(r) {
    const out = [], plus = r.dead_streak_capped ? "+" : "";
    if ((r.status === "RESURRECTED" || r.status === "TWITCHING") && r.dead_streak_days) out.push(`dead for ${r.dead_streak_days}${plus} days`);
    else if (r.status === "BURIED" && r.dead_streak_days) out.push(`no pulse for ${r.dead_streak_days}${plus} days`);
    if (r.volume_24h != null) {
      let line = "24h volume " + usd(r.volume_24h);
      if (r.status === "RESURRECTED" || r.status === "COMEBACK") {
        if (r.baseline_usd != null && r.baseline_usd < 100) line += "  ·  from near zero";
        else if (r.multiple) line += `  ·  ${Math.round(r.multiple).toLocaleString("en-US")}x its old normal`;
      }
      out.push(line);
    }
    if (r.liquidity_usd != null) out.push("liquidity " + usd(r.liquidity_usd));
    if (r.age_days != null) out.push(`age ${r.age_days} days`);
    return out.slice(0, 3);
  }
  function renderCard(r, brand = "RESURRECTION TRACKER", when = new Date()) {
    const c = COLORS[r.status] || "#8a8f98";
    const date = when.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric", timeZone: "UTC" });
    const ticker = "$" + (r.symbol || "?").toUpperCase().slice(0, 14);
    const rows = cardLines(r).map((t, i) => `<text x="80" y="${430 + i * 58}" font-size="40" fill="#d7dde3">${esc(t)}</text>`).join("");
    const warn = r.warnings.length ? `<text x="80" y="600" font-size="22" fill="#ff8a3d">⚠ ${esc(r.warnings[0].slice(0, 80))}</text>` : "";
    return `<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="675" viewBox="0 0 1200 675" font-family="Inter, Helvetica, Arial, sans-serif">` +
      `<rect width="1200" height="675" fill="#0b0f0c"/><rect width="14" height="675" fill="${c}"/>` +
      `<text x="80" y="90" font-size="26" letter-spacing="4" fill="#8a8f98">${esc(brand)}</text>` +
      `<text x="1120" y="90" font-size="26" fill="#8a8f98" text-anchor="end">${esc(date)}</text>` +
      `<text x="80" y="200" font-size="64" font-weight="800" letter-spacing="6" fill="${c}">${esc(HEADLINE[r.status] || r.status)}</text>` +
      `<text x="80" y="330" font-size="120" font-weight="800" fill="#ffffff">${esc(ticker)}</text>` +
      rows + warn +
      `<text x="80" y="650" font-size="20" fill="#5c636b">dead = under $1K volume a day (7-day median)</text><text x="1120" y="650" font-size="20" fill="#5c636b" text-anchor="end">Data: GeckoTerminal · not financial advice</text></svg>`;
  }

  const api = { PARAMS, classify, snapshotFromJson, fetchSnapshot, renderCard, usd, isoDay, dayNum };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.Tracker = api;
})(typeof window !== "undefined" ? window : globalThis);
