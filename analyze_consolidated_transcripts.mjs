import fs from "node:fs";
import path from "node:path";

const MONTHS = new Map(
  [
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
  ].map((month, index) => [month, index + 1]),
);

const TIMELINES = {
  "less than a week": 7,
  "a week to a month": 30,
  "one to three months": 90,
};

const inputPath = process.argv[2];

if (!inputPath) {
  throw new Error("Usage: node analyze_consolidated_transcripts.mjs <consolidated.json>");
}

const consolidated = JSON.parse(fs.readFileSync(inputPath, "utf8"));

function squish(value) {
  return value.replace(/\s+/g, " ").trim();
}

function money(value) {
  return Math.round(value * 100) / 100;
}

function folderDate(folder) {
  const match = folder.match(/-(\d{2})-(\d{2})-(\d{4})(?:-|$)/);
  if (!match) return null;
  return new Date(`${match[3]}-${match[2]}-${match[1]}T12:00:00Z`);
}

function tickerFrom(folder, text) {
  const fromFolder = folder.match(/^([A-Z]{1,5})-/);
  if (fromFolder) return fromFolder[1].replace(/-audio$/, "");
  if (/\bby-do stock\b/i.test(text)) return "BIDU";
  const spoken = text.match(/ticker symbol[, ]+([A-Z](?:[- ]?[A-Z]){0,5})/i);
  return spoken ? spoken[1].replace(/[^A-Za-z]/g, "").toUpperCase() : null;
}

function isoDate(month, day, baseDate) {
  const monthNumber = MONTHS.get(month.toLowerCase());
  if (!monthNumber || !baseDate) return null;
  let year = baseDate.getUTCFullYear();
  const candidate = new Date(Date.UTC(year, monthNumber - 1, day, 12));
  if (candidate < new Date(baseDate.getTime() - 60 * 24 * 60 * 60 * 1000)) year += 1;
  return `${year}-${String(monthNumber).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

function timestampFor(segment, baseDate) {
  const text = segment.text;
  const dateMatch = text.match(
    /(?:on |happened on )?(January|February|March|April|May|June|July|August|September|October|November|December) (\d{1,2})(?:st|nd|rd|th)?(?:,? (\d{4}))?/i,
  );
  if (!dateMatch || !baseDate) return null;
  const day = Number(dateMatch[2]);
  let date = isoDate(dateMatch[1], day, baseDate);
  if (dateMatch[3]) date = `${dateMatch[3]}-${date.slice(5)}`;
  const timeMatch = text.match(
    /at (?:the )?(\d{1,2})(?:[:.](\d{2})|(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)(?: at (?:the )?(\d{1,2})(?:st|nd|rd|th)? (?:second )?mark)?/i,
  );
  if (!timeMatch) return null;
  let hour = Number(timeMatch[1]);
  const minute = Number(timeMatch[2] || timeMatch[3] || 0);
  const pm = timeMatch[4].toLowerCase().startsWith("p");
  if (pm && hour < 12) hour += 12;
  if (!pm && hour === 12) hour = 0;
  const second = Number(timeMatch[5] || 0);
  return `${date}T${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}:${String(second).padStart(2, "0")}`;
}

function optionMentions(text, baseDate) {
  text = text.replace(
    /\b(one|two|three|four|five|six|seven|eight|nine|ten) strike\b/gi,
    (_, word) =>
      `${
        {
          one: 1,
          two: 2,
          three: 3,
          four: 4,
          five: 5,
          six: 6,
          seven: 7,
          eight: 8,
          nine: 9,
          ten: 10,
        }[word.toLowerCase()]
      } strike`,
  );
  const mentions = [];
  const optionPattern =
    /(?:these |the )?(January|February|March|April|May|June|July|August|September|October|November|December) (\d{1,2})(?:st|nd|rd|th)?(?:,? (\d{4}))? options?.{0,40}? at the ([\d.]+)(?:st|nd|rd|th)? str(?:ike|aight) (calls?|puts?)/gi;
  for (const match of text.matchAll(optionPattern)) {
    const expiration = isoDate(match[1], Number(match[2]), baseDate);
    mentions.push({
      _index: match.index,
      expiration_date: match[3] ? `${match[3]}-${expiration.slice(5)}` : expiration,
      strike: Number(match[4]),
      type: match[5].toLowerCase().startsWith("call") ? "call" : "put",
      symbol_text: null,
    });
  }
  const expirationPatterns = [
    /(?:these |the )?(January|February|March|April|May|June|July|August|September|October|November|December) (\d{1,2})(?:st|nd|rd|th)?(?:,? (\d{4}))? options?/gi,
    /expir(?:e|ed) (January|February|March|April|May|June|July|August|September|October|November|December) (\d{1,2})(?:st|nd|rd|th)?(?:,? (\d{4}))?/gi,
  ];
  const expirations = expirationPatterns.flatMap((pattern) =>
    [...text.matchAll(pattern)].map((match) => {
      const expiration = isoDate(match[1], Number(match[2]), baseDate);
      return {
        _index: match.index,
        expiration_date: match[3] ? `${match[3]}-${expiration.slice(5)}` : expiration,
      };
    }),
  );
  for (const match of text.matchAll(/March 2020-26/gi)) {
    expirations.push({ _index: match.index, expiration_date: "2026-03-20" });
  }
  const strikePattern = /([\d.]+)(?:st|nd|rd|th)? str(?:ike|aight) (calls?|puts?)/gi;
  for (const match of text.matchAll(strikePattern)) {
    const prior = expirations
      .filter((expiration) => expiration._index <= match.index && match.index - expiration._index < 320)
      .at(-1);
    const fallback = expirations.length === 1 ? expirations[0] : null;
    const expiration = prior || fallback;
    if (expiration) {
      mentions.push({
        _index: match.index,
        expiration_date: expiration.expiration_date,
        strike: Number(match[1]),
        type: match[2].toLowerCase().startsWith("call") ? "call" : "put",
        symbol_text: null,
      });
    }
  }
  const suffixPattern = /and (?:the )?([\d.]+) strike (calls?|puts?)/gi;
  for (const match of text.matchAll(suffixPattern)) {
    const prior = mentions.findLast((mention) => mention._index < match.index);
    if (prior) {
      mentions.push({
        _index: match.index,
        expiration_date: prior.expiration_date,
        strike: Number(match[1]),
        type: match[2].toLowerCase().startsWith("call") ? "call" : "put",
        symbol_text: null,
      });
    }
  }
  return mentions;
}

function windowText(segments, startIndex, endIndex) {
  return squish(segments.slice(startIndex, endIndex + 1).map((segment) => segment.text).join(" "));
}

function segmentWindows(segments) {
  const windows = [];
  for (let index = 0; index < segments.length; index += 1) {
    const text = segments[index].text;
    if (
      /(options time|unusual (?:option|trade)|most unusual|trade happened|quantity of|strike calls?|strike puts?|open interest|contract costs?|option price|price of|rolling|rolled|closed|opening new|new open trade|vertical)/i.test(
        text,
      )
    ) {
      const start = Math.max(0, index - 1);
      const end = Math.min(segments.length - 1, index + 2);
      const previous = windows.at(-1);
      if (previous && start <= previous.end + 1) {
        previous.end = Math.max(previous.end, end);
      } else {
        windows.push({ start, end });
      }
    }
  }
  return windows.map((window) => ({
    ...window,
    startTime: segments[window.start].start,
    endTime: segments[window.end].end,
    text: windowText(segments, window.start, window.end),
  }));
}

function findEventWindow(windows) {
  return (
    windows.find((window) => /options time.*(?:happened|trade)/i.test(window.text)) ||
    windows.find((window) => /most unusual trade happened/i.test(window.text)) ||
    windows.find((window) => /unusual trade.*(?:options|strike)/i.test(window.text)) ||
    windows.find((window) => /strike (?:calls?|puts?)/i.test(window.text)) ||
    null
  );
}

function estimateQuantity(text) {
  const opening = [...text.matchAll(/equals? ([\d,]+) new contracts opened/gi)].at(-1);
  if (opening) return Number(opening[1].replace(/,/g, ""));
  const quantity = [...text.matchAll(/quantity of ([\d,]+) contracts/gi)].at(-1);
  if (quantity) return Number(quantity[1].replace(/,/g, ""));
  const total = [...text.matchAll(/(?:a total of|total number of contracts traded,?) ([\d,]+) contracts/gi)].at(-1);
  if (total) return Number(total[1].replace(/,/g, ""));
  const volume = [...text.matchAll(/(?:had|up to|reaching|trade,?) ([\d,]+) contracts(?: traded|,? multiply)?/gi)].at(-1);
  if (volume) return Number(volume[1].replace(/,/g, ""));
  return null;
}

function estimatePrice(text) {
  const dollarContract = [...text.matchAll(/each (?:options? )?contract costs? \$?([\d,]+(?:\.\d+)?)/gi)].at(-1);
  if (dollarContract) {
    const perContract = Number(dollarContract[1].replace(/,/g, ""));
    return { price_per_share: money(perContract / 100), price_per_contract: perContract };
  }
  const optionPrice = [...text.matchAll(/(?<!strike )\b(?:options? )?price (?:of|is|by) \$?([\d.]+)/gi)].at(-1);
  if (optionPrice) {
    const perShare = Number(optionPrice[1]);
    return { price_per_share: perShare, price_per_contract: money(perShare * 100) };
  }
  const priced = [...text.matchAll(/priced? at \$?([\d.]+) per contract/gi)].at(-1);
  if (priced) {
    const perShare = Number(priced[1]);
    return { price_per_share: perShare, price_per_contract: money(perShare * 100) };
  }
  return { price_per_share: null, price_per_contract: null };
}

function nearbyTradeText(windows, mention) {
  const window = windows.find((item) => item.text.includes(mention.expiration_date?.slice(5, 7) ?? "__"));
  return window?.text ?? windows.map((item) => item.text).join(" ");
}

function optionKey(instrument) {
  return [instrument.expiration_date, instrument.strike, instrument.type].join("|");
}

function roleFor(text, instrument) {
  const strike = String(instrument.strike).replace(".", "\\.");
  const around = new RegExp(`(?:closed|closing|rolled from)[^.]{0,120}${strike} strike|${strike} strike[^.]{0,120}(?:closed|closing|rolled from)`, "i");
  if (around.test(text)) return "closing_trade";
  if (/rolled? (?:their |the |our )?.{0,80}(?:into|to).{0,180}strike/i.test(text)) return "rolled_to_trade";
  if (/vertical|spread/i.test(text) && instrument.type === "call") {
    const callStrikes = [...text.matchAll(/([\d.]+) strike calls?/gi)].map((match) => Number(match[1]));
    if (callStrikes.length > 1 && instrument.strike === Math.max(...callStrikes)) return "hedge";
  }
  return "primary_open_trade";
}

function detectUnderlying(text, ticker) {
  if (ticker === "BIDU" && /\bby-do stock\b/i.test(text)) return "Baidu";
  const candidates = [
    new RegExp(`\\b([A-Z][A-Za-z0-9 .&'-]{1,40}) stock,? ticker symbol ${ticker}\\b`),
    /\bbuy or sell ([A-Z][A-Za-z0-9 .&'-]{1,40}) stock\b/,
    /\bon ([A-Z][A-Za-z0-9 .&'-]{1,40}) stock\b/,
  ];
  for (const pattern of candidates) {
    const match = text.match(pattern);
    if (match) return squish(match[1]).replace(/^(?:on|a|the) /i, "");
  }
  return null;
}

function tradeType(text, instruments) {
  const labels = [];
  if (/negative delta|short bearish|short in bearish|going short/i.test(text)) labels.push("bearish");
  if (/positive delta|long bullish|long in bullish|going long|buy signal|bought these/i.test(text)) labels.push("bullish");
  if (/roll|rolled|rolling/i.test(text)) labels.push("roll");
  if (/clos(?:e|ed|ing)|exit/i.test(text)) labels.push("closing");
  if (/open(?:ed|ing)|new open|open interest.*jump|bought these/i.test(text)) labels.push("opening");
  if (!labels.includes("bearish") && !labels.includes("bullish")) {
    if (instruments.every((item) => item.type === "put")) labels.push("bearish");
    if (instruments.some((item) => item.type === "call")) labels.push("bullish");
  }
  return [...new Set(labels.length ? labels : ["unknown"])];
}

function timeline(tradeDatetime, instruments) {
  if (!tradeDatetime || !instruments[0]?.expiration_date) return "unknown";
  const start = new Date(`${tradeDatetime.slice(0, 10)}T12:00:00Z`);
  const end = new Date(`${instruments[0].expiration_date}T12:00:00Z`);
  const days = Math.ceil((end - start) / (24 * 60 * 60 * 1000));
  for (const [label, maximum] of Object.entries(TIMELINES)) {
    if (days <= maximum) return label;
  }
  return "longer than three months";
}

function evidenceFor(windows, eventWindow) {
  const useful = [eventWindow, windows.find((window) => /open interest|bought|sold|rolled|closed|long bullish|short bearish/i.test(window.text))]
    .filter(Boolean)
    .filter((window, index, values) => values.findIndex((value) => value.start === window.start) === index)
    .slice(0, 2);
  return useful.map((window) => ({
    source: "transcript",
    time_range_seconds: [window.startTime, window.endTime],
    note: squish(window.text).slice(0, 220),
  }));
}

function tradeSummary(ticker, trades, types) {
  const legs = trades
    .map((trade) => {
      const instrument = trade.instrument;
      if (!instrument?.expiration_date || instrument.strike == null || !instrument.type) return null;
      return `${instrument.expiration_date} ${instrument.strike} ${instrument.type}${instrument.type.endsWith("s") ? "" : "s"}`;
    })
    .filter(Boolean)
    .join(" and ");
  if (!legs) {
    return `The transcript flags unusual options activity for ${ticker ?? "this ticker"}, but the structured option leg is not fully stated in the extracted transcript evidence.`;
  }
  const stance = types.filter((type) => ["bullish", "bearish", "roll", "opening", "closing", "hedging", "income"].includes(type));
  return `The transcript describes ${stance.length ? stance.join(", ") : "unusual"} activity in ${legs} for ${ticker ?? "this ticker"}.`;
}

function analyze(folder, segments) {
  const baseDate = folderDate(folder);
  const fullText = squish(segments.map((segment) => segment.text).join(" "));
  const windows = segmentWindows(segments);
  const eventWindow = findEventWindow(windows);
  const analysisText = windows.map((window) => window.text).join(" ");
  const mentions = optionMentions(analysisText, baseDate);
  const instruments = [...new Map(mentions.map((mention) => [optionKey(mention), mention])).values()]
    .slice(0, 4)
    .map(({ _index, ...instrument }) => instrument);
  const tradeDatetime =
    segments.map((segment) => timestampFor(segment, baseDate)).find(Boolean) ||
    (baseDate ? baseDate.toISOString().slice(0, 10) + "T00:00:00" : null);
  const commonQuantity = estimateQuantity(analysisText);
  const commonPrice = estimatePrice(analysisText);
  const trades = instruments.map((instrument) => ({
    role: roleFor(analysisText, instrument),
    instrument,
    quantity_contracts: commonQuantity,
    price_per_share: commonPrice.price_per_share,
    price_per_contract: commonPrice.price_per_contract,
    notional_value_usd:
      commonQuantity && commonPrice.price_per_contract
        ? money(commonQuantity * commonPrice.price_per_contract)
        : null,
  }));
  if (!trades.length) {
    trades.push({
      role: "unknown",
      instrument: {
        expiration_date: null,
        strike: null,
        type: null,
        symbol_text: null,
      },
      quantity_contracts: commonQuantity,
      price_per_share: commonPrice.price_per_share,
      price_per_contract: commonPrice.price_per_contract,
      notional_value_usd: null,
    });
  }
  const ticker = tickerFrom(folder, fullText);
  const types = tradeType(analysisText, instruments);
  return {
    source_folder: folder,
    ticker,
    underlying: detectUnderlying(fullText, ticker),
    trade_datetime: tradeDatetime,
    timezone: null,
    trades,
    analysis: {
      trade_type: types,
      summary: tradeSummary(ticker, trades, types),
      payoff_timeline: timeline(tradeDatetime, instruments),
      confidence: trades.some((trade) => trade.instrument.expiration_date && trade.instrument.strike) ? "medium" : "low",
    },
    evidence: evidenceFor(windows, eventWindow),
  };
}

const analyzed = Object.fromEntries(
  Object.entries(consolidated).map(([folder, item]) => {
    if (Array.isArray(item)) return [folder, analyze(folder, item)];
    if (!item.ticker && folder.startsWith("How Smart Money Made 295% Profit")) {
      item.ticker = "BIDU";
      item.underlying ??= "Baidu";
    }
    item.analysis.summary = tradeSummary(item.ticker, item.trades ?? [], item.analysis.trade_type ?? []);
    return [folder, item];
  }),
);

fs.writeFileSync(inputPath, `${JSON.stringify(analyzed, null, 2)}\n`);
console.log(`Analyzed ${Object.keys(analyzed).length} transcript entries in ${path.relative(process.cwd(), inputPath)}.`);
