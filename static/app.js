"use strict";

const number = value => Number(value).toLocaleString(undefined, { maximumFractionDigits: 8 });
const node = id => document.getElementById(id);

async function getJSON(path) {
  const response = await fetch(path, { cache: "no-store", headers: { Accept: "application/json" } });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
  return payload;
}

function marketCard(pair) {
  const card = document.createElement("article");
  card.className = "card";
  const symbol = document.createElement("div");
  symbol.className = "label";
  symbol.textContent = pair.pair;
  const price = document.createElement("div");
  price.className = "price";
  price.textContent = number(pair.last);
  const bidAsk = document.createElement("div");
  bidAsk.className = "metrics";
  bidAsk.textContent = `Bid ${number(pair.bid)} · Ask ${number(pair.ask)}`;
  const details = document.createElement("div");
  details.className = "metrics";
  const spread = pair.spreadPct == null ? "n/a" : `${Number(pair.spreadPct).toFixed(3)}%`;
  details.textContent = `24h volume ${number(pair.volume24h)} · Spread ${spread}`;
  card.append(symbol, price, bidAsk, details);
  return card;
}

function showMarket(state) {
  const region = node("market");
  const market = state.market;
  region.replaceChildren();
  if (!market || !Array.isArray(market.pairs) || market.pairs.length === 0) {
    const message = document.createElement("article");
    message.className = "card warning";
    message.textContent = "Kraken public market data is unavailable from this instance.";
    region.append(message);
    node("market-status").textContent = state.market_feed.error || "No successful ticker snapshot yet.";
    return;
  }
  for (const pair of market.pairs) region.append(marketCard(pair));
  node("market-status").textContent = `Last successful public snapshot: ${market.observedAt || "unknown"}${market.warning ? ` · ${market.warning}` : ""}`;
}

function showCvar(cvar) {
  const status = node("cvar-status");
  const region = node("cvar-assets");
  region.replaceChildren();
  if (cvar.status !== "available" || !cvar.assets || Object.keys(cvar.assets).length === 0) {
    status.className = "muted";
    status.textContent = cvar.reason || "No measured OHLC dataset is available.";
    return;
  }
  status.className = "ok";
  status.textContent = `Descriptive measurements generated ${cvar.generated_at_utc || "at an unspecified time"}; not a forecast or strategy backtest.`;
  for (const [asset, metrics] of Object.entries(cvar.assets)) {
    const card = document.createElement("article");
    card.className = "card";
    const title = document.createElement("strong");
    title.textContent = asset;
    const content = document.createElement("p");
    const es = metrics.historical_expected_shortfall_95_log_loss;
    const var95 = metrics.historical_var_95_log_loss;
    content.textContent = `Bars: ${metrics.bars ?? "n/a"} · Historical 95% VaR: ${var95 ?? "n/a"} · Historical 95% expected shortfall: ${es ?? "n/a"}`;
    card.append(title, content);
    region.append(card);
  }
}

async function load() {
  node("market-status").textContent = "Refreshing public data…";
  try {
    const [mode, state, cvar, audit] = await Promise.all([
      getJSON("/api/mode"),
      getJSON("/api/state"),
      getJSON("/api/cvar"),
      getJSON("/api/audit/tail?limit=8"),
    ]);
    node("mode").textContent = mode.mode;
    node("strategy").textContent = state.strategy.status === "not_running" ? "Not running" : state.strategy.status;
    node("portfolio").textContent = state.portfolio.status === "not_running" ? "Not running" : state.portfolio.status;
    showMarket(state);
    showCvar(cvar);
    node("audit-status").textContent = audit.ok
      ? `Hash chain verified · ${audit.count} records · head ${audit.head_hash}`
      : "Audit verification failed.";
    const tail = node("audit-tail");
    tail.replaceChildren();
    for (const record of audit.records.slice().reverse()) {
      const item = document.createElement("li");
      item.textContent = `${record.ts ? new Date(record.ts * 1000).toISOString() : "time unknown"} · ${record.action || "event"} · ${record.run_id || "run unknown"}`;
      tail.append(item);
    }
  } catch (error) {
    node("market-status").textContent = `Public API unavailable: ${error.message}`;
    node("audit-status").textContent = "API status unavailable.";
  }
}

node("refresh").addEventListener("click", load);
load();
window.setInterval(load, 15000);
