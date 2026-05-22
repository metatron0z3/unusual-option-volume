import fs from "node:fs/promises";
import path from "node:path";

const NOW = new Date("2026-05-22T23:59:59Z");
const inputPath = process.argv[2];

if (!inputPath) {
  throw new Error("Usage: node build_post_trade_analysis.mjs <consolidated.json>");
}

function round(value, digits = 2) {
  if (value == null || Number.isNaN(value)) return null;
  return Number(value.toFixed(digits));
}

function day(value) {
  return value?.slice(0, 10) ?? null;
}

function utcDate(value) {
  return value ? new Date(`${day(value)}T12:00:00Z`) : null;
}

function unix(date) {
  return Math.floor(date.getTime() / 1000);
}

function plural(value) {
  return value === 1 ? "" : "s";
}

function formatPremium(value) {
  return value == null ? "an unknown premium" : `$${value} per share`;
}

function viableByDate(trade, tradeDate) {
  const expiry = trade.instrument?.expiration_date;
  return !tradeDate || !expiry || expiry >= tradeDate;
}

function preferViableTrade(trades, tradeDate) {
  return trades.find((trade) => viableByDate(trade, tradeDate)) ?? trades[0] ?? null;
}

function selectMeasuredTrade(trades, tradeDate) {
  const rolled = trades.filter((trade) => trade.role === "rolled_to_trade");
  if (rolled.length) {
    return preferViableTrade([...rolled].sort((left, right) =>
      (right.instrument?.expiration_date ?? "").localeCompare(left.instrument?.expiration_date ?? ""),
    ), tradeDate);
  }

  const primary = trades.filter((trade) => trade.role === "primary_open_trade");
  if (primary.length) return preferViableTrade(primary, tradeDate);
  return trades[0] ?? null;
}

function nearestRow(rows, target) {
  if (!target || !rows.length) return null;
  const targetTime = utcDate(target).getTime();
  return [...rows].sort((left, right) => {
    const leftGap = Math.abs(utcDate(left.date).getTime() - targetTime);
    const rightGap = Math.abs(utcDate(right.date).getTime() - targetTime);
    if (leftGap !== rightGap) return leftGap - rightGap;
    return right.date.localeCompare(left.date);
  })[0];
}

function rowsThrough(rows, target) {
  if (!target) return rows;
  return rows.filter((row) => row.date <= target);
}

function windowRows(rows, start, end) {
  return rows.filter((row) => (!start || row.date >= start) && (!end || row.date <= end));
}

function hasMultipleOpenExposures(trades, measured) {
  const openRoles = new Set(["primary_open_trade", "rolled_to_trade", "hedge"]);
  const openTrades = trades.filter((trade) => openRoles.has(trade.role));
  if (openTrades.some((trade) => trade.role === "hedge")) return true;
  return openTrades.filter((trade) => trade !== measured).length > 0;
}

function isUsableSingleLeg(trades, measured) {
  if (!measured) return false;
  if (!["primary_open_trade", "rolled_to_trade"].includes(measured.role)) return false;
  return !hasMultipleOpenExposures(trades, measured);
}

function instrumentDescription(instrument) {
  if (!instrument) return "an unidentified option leg";
  const expiry = instrument.expiration_date ?? "unknown expiry";
  const strike = instrument.strike == null ? "unknown-strike" : `$${instrument.strike}`;
  return `${expiry} ${strike} ${instrument.type ?? "option"}`;
}

function payoffNeed(instrument) {
  if (instrument?.type === "call") return "finish above the strike by more than the paid premium";
  if (instrument?.type === "put") return "finish below the strike by more than the paid premium";
  return "resolve with a supported payoff";
}

async function fetchRows(ticker, startDate, endDate) {
  const query = new URLSearchParams({
    period1: String(unix(startDate)),
    period2: String(unix(endDate)),
    interval: "1d",
    events: "history",
    includePrePost: "false",
  });
  const response = await fetch(
    `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(ticker)}?${query}`,
  );
  if (!response.ok) throw new Error(`${ticker}: HTTP ${response.status}`);
  const payload = await response.json();
  const result = payload.chart?.result?.[0];
  if (!result) throw new Error(`${ticker}: no chart result`);

  const quote = result.indicators?.quote?.[0] ?? {};
  return (result.timestamp ?? [])
    .map((timestamp, index) => ({
      date: new Date(timestamp * 1000).toISOString().slice(0, 10),
      close: quote.close?.[index],
      high: quote.high?.[index],
      low: quote.low?.[index],
    }))
    .filter((row) => row.close != null)
    .map((row) => ({
      date: row.date,
      close: round(row.close),
      high: round(row.high),
      low: round(row.low),
    }));
}

async function loadPreTrade(folder, record, datedName) {
  if (record?.["pre-trade"]?.trades) return record["pre-trade"];
  if (record?.trades) return record;

  const archivedPath = path.join(
    "output",
    "archive",
    `archive-${datedName}`,
    "output",
    "z2LLM",
    folder,
    `${folder}-analysis.json`,
  );

  try {
    return JSON.parse(await fs.readFile(archivedPath, "utf8"));
  } catch {
    throw new Error(
      `${folder}: input record has no pre-trade trades and ${archivedPath} could not be loaded`,
    );
  }
}

function limitationList(preTrade, measured, usableSingleLeg, priceError, tradeRow, resolutionRow, final) {
  const limitations = [];
  const instrument = measured?.instrument ?? {};
  if (!measured) limitations.push("No trade leg was available in the pre-trade record.");
  if (measured && !["primary_open_trade", "rolled_to_trade"].includes(measured.role)) {
    limitations.push("The pre-trade record has no supported open leg to measure.");
  }
  if (measured && !usableSingleLeg) {
    limitations.push("Multiple open or hedging legs are present and the net payoff structure is not fully supported.");
  }
  if (instrument.expiration_date == null) limitations.push("The measured leg has no expiration date.");
  if (instrument.expiration_date && day(preTrade.trade_datetime) > instrument.expiration_date) {
    limitations.push("The measured leg expires before the recorded trade datetime.");
  }
  if (instrument.strike == null || instrument.type == null) {
    limitations.push("The measured option instrument is missing strike or option type.");
  }
  if (measured?.price_per_share == null) limitations.push("The measured leg has no paid premium per share.");
  if (priceError) limitations.push(`Historical price data was unavailable: ${priceError}.`);
  if (!tradeRow) limitations.push("No trade-date or nearest daily close was available.");
  if (!resolutionRow) limitations.push("No expiry or last-available daily close was available.");
  if (resolutionRow && !final) limitations.push("The option expiry is after the analysis date.");
  return limitations;
}

function postTrade(preTrade, rows, priceError) {
  const trades = preTrade.trades ?? [];
  const measured = selectMeasuredTrade(trades, day(preTrade.trade_datetime));
  const instrument = measured?.instrument ?? {};
  const tradeDate = day(preTrade.trade_datetime);
  const expiry = instrument.expiration_date ?? null;
  const final = Boolean(expiry && utcDate(expiry) <= NOW);
  const tradeRow = nearestRow(rows, tradeDate);
  const resolutionPool = final ? rows : rowsThrough(rows, day(NOW.toISOString()));
  const resolutionRow = final ? nearestRow(resolutionPool, expiry) : resolutionPool.at(-1) ?? null;
  const lastRow = rowsThrough(rows, day(NOW.toISOString())).at(-1) ?? null;
  const hitRows = windowRows(rows, tradeRow?.date, resolutionRow?.date);
  const hit =
    !measured || instrument.strike == null || !hitRows.length
      ? null
      : instrument.type === "call"
        ? hitRows.some((row) => row.high != null && row.high >= instrument.strike)
        : instrument.type === "put"
          ? hitRows.some((row) => row.low != null && row.low <= instrument.strike)
          : null;
  const usableSingleLeg = isUsableSingleLeg(trades, measured);
  const limitations = limitationList(
    preTrade,
    measured,
    usableSingleLeg,
    priceError,
    tradeRow,
    resolutionRow,
    final,
  );
  const enoughForPayoff =
    usableSingleLeg &&
    final &&
    day(preTrade.trade_datetime) <= expiry &&
    resolutionRow &&
    instrument.strike != null &&
    ["call", "put"].includes(instrument.type) &&
    measured?.price_per_share != null;

  const intrinsic = enoughForPayoff
    ? instrument.type === "call"
      ? Math.max(0, resolutionRow.close - instrument.strike)
      : Math.max(0, instrument.strike - resolutionRow.close)
    : null;
  const profitLoss = intrinsic == null ? null : intrinsic - measured.price_per_share;
  const returnPercent =
    profitLoss == null || !measured.price_per_share
      ? null
      : (profitLoss / measured.price_per_share) * 100;
  const verdict =
    !enoughForPayoff
      ? "INCOMPLETE"
      : Math.abs(profitLoss) < 0.005
        ? "BREAKEVEN"
        : profitLoss > 0
          ? "PROFIT"
          : "LOSS";
  const status = verdict === "INCOMPLETE" ? "incomplete" : "completed";

  const performance = tradeRow && resolutionRow
    ? `${preTrade.ticker} closed at $${tradeRow.close} on ${tradeRow.date} and at $${resolutionRow.close} on ${resolutionRow.date}${final ? " for the expiry measurement" : " as the last available measurement before expiry"}.`
    : `Post-trade daily closes were not sufficient to measure ${preTrade.ticker} from trade date to expiry.`;
  const assessment = enoughForPayoff
    ? `At the measured close, intrinsic value was $${round(intrinsic)} per share versus $${measured.price_per_share} premium, for $${round(profitLoss)} per-share P&L and ${round(returnPercent)}% return on premium.`
    : "The supported expiry payoff cannot be finalized from the available single-leg parameters and daily price history.";

  return {
    source_folder: preTrade.source_folder,
    ticker: preTrade.ticker,
    trade_datetime: preTrade.trade_datetime,
    measured_trade: measured == null
      ? null
      : {
          role: measured.role,
          instrument: measured.instrument ?? null,
          quantity_contracts: measured.quantity_contracts ?? null,
          premium_paid_per_share: measured.price_per_share ?? null,
          premium_paid_per_contract: measured.price_per_contract ?? null,
          notional_value_usd: measured.notional_value_usd ?? null,
        },
    price_history: {
      provider: "Yahoo Finance chart API",
      trade_date_close: tradeRow == null ? null : { date: tradeRow.date, close: tradeRow.close },
      expiry_or_resolution_close:
        resolutionRow == null
          ? null
          : { date: resolutionRow.date, close: resolutionRow.close, is_final: final },
      last_available_close: lastRow == null ? null : { date: lastRow.date, close: lastRow.close },
      strike_hit_during_payoff_window: hit,
    },
    profitability: {
      verdict,
      status,
      basis: "expiry intrinsic value after premium paid",
      intrinsic_value_per_share: round(intrinsic),
      profit_loss_per_share: round(profitLoss),
      return_percent: round(returnPercent),
    },
    analysis: {
      trade_setup: `Measured the ${measured?.role ?? "unavailable trade"} in ${instrumentDescription(instrument)} at ${formatPremium(measured?.price_per_share)}; profitability required it to ${payoffNeed(instrument)} by expiry.`,
      context_at_the_time: preTrade.analysis?.summary
        ? `The pre-trade record states: ${preTrade.analysis.summary}`
        : "The pre-trade record did not provide a trade-date context summary.",
      performance_analysis: performance,
      profit_loss_assessment: assessment,
      lessons_reflections: verdict === "INCOMPLETE"
        ? `Direction alone is not enough to grade this trade while ${limitations.length} material limitation${plural(limitations.length)} ${limitations.length === 1 ? "remains" : "remain"}.`
        : "The unusual-volume signal still had to clear strike and premium at the payoff measurement date.",
      data_limitations: limitations,
      confidence: verdict === "INCOMPLETE" || limitations.length > 0 ? "medium" : "high",
    },
    evidence: [
      {
        source: "price_history",
        provider: "Yahoo Finance chart API",
        note: "Daily OHLC rows supplied trade-date, payoff-window, and expiry or last-available close measurements.",
      },
      {
        source: "pre-trade",
        note: "Measured trade fields and trade-date context came from the consolidated pre-trade record.",
      },
    ],
  };
}

const input = JSON.parse(await fs.readFile(inputPath, "utf8"));
const datedName = path.basename(inputPath).replace(/^consolidated-/, "").replace(/\.json$/, "");
const rowsByTicker = new Map();
const output = {};

for (const folder of Object.keys(input).sort()) {
  const preTrade = await loadPreTrade(folder, input[folder], datedName);
  const measured = selectMeasuredTrade(preTrade.trades ?? [], day(preTrade.trade_datetime));
  const tradeDate = utcDate(preTrade.trade_datetime) ?? new Date("2025-01-01T12:00:00Z");
  const expiryDate = utcDate(measured?.instrument?.expiration_date);
  const rawFetchEnd = new Date(Math.min((expiryDate ?? NOW).getTime(), NOW.getTime()));
  const fetchEnd = rawFetchEnd < tradeDate ? new Date(tradeDate) : rawFetchEnd;
  fetchEnd.setUTCDate(fetchEnd.getUTCDate() + 8);
  const fetchStart = new Date(tradeDate);
  fetchStart.setUTCDate(fetchStart.getUTCDate() - 8);
  const key = [preTrade.ticker, fetchStart.toISOString().slice(0, 10), fetchEnd.toISOString().slice(0, 10)].join("|");
  let priceError = null;

  if (!rowsByTicker.has(key)) {
    try {
      rowsByTicker.set(key, await fetchRows(preTrade.ticker, fetchStart, fetchEnd));
    } catch (error) {
      rowsByTicker.set(key, []);
      priceError = error.message;
    }
  }

  output[folder] = {
    "pre-trade": preTrade,
    "post-trade": postTrade(preTrade, rowsByTicker.get(key), priceError),
  };
}

await fs.mkdir("results", { recursive: true });
const outputPath = path.join("results", `analyzed-${datedName}.json`);
await fs.writeFile(outputPath, `${JSON.stringify(output, null, 2)}\n`);
JSON.parse(await fs.readFile(outputPath, "utf8"));
console.log(`Wrote ${outputPath} with ${Object.keys(output).length} analyzed records.`);
