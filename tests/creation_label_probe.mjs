// A test helper for the creation team's window template: the labels a Pine script draws, run on PineTS.
// The desk's runner (futuresfund/pinets_run.mjs) returns a script's trades and numeric plots; the "No trade in
// window" labels of the two-window skeleton are neither, so this probe runs the same PineTS bundle and prints
// every label PineTS kept, with its bar index and text. Input on stdin: {"bundle", "source", "symbol", "pointvalue",
// "mintick", "candles": [{open, high, low, close, volume, openTime}]}. Output: {"labels": [{"x", "text"}]}.
import fs from "node:fs";
import { pathToFileURL } from "node:url";

const request = JSON.parse(fs.readFileSync(0, "utf8"));
const { PineTS } = await import(pathToFileURL(request.bundle).href);

// The desk's runner (pinets_run.mjs arm) gives strategy() what PineTS needs to hold a position as TradingView does:
// without margin_long=0 and margin_short=0 a $50,000 account cannot hold one NQ contract, no position opens, and a
// label that depends on an open trade is never drawn. The same arguments are added here, when the script lacks them.
function arm(source) {
  const start = source.search(/strategy\s*\(/);
  if (start < 0) return source;
  const open = source.indexOf("(", start);
  let depth = 0;
  for (let index = open; index < source.length; index += 1) {
    const char = source[index];
    if (char === "(") depth += 1;
    else if (char === ")") {
      depth -= 1;
      if (depth === 0) {
        const call = source.slice(open + 1, index);
        const extras = [
          ["margin_long", "0"],
          ["margin_short", "0"],
          ["initial_capital", "50000"],
          ["default_qty_type", "strategy.fixed"],
          ["default_qty_value", "1"],
        ].filter(([name]) => !new RegExp(`\\b${name}\\s*=`).test(call));
        if (!extras.length) return source;
        const addition = extras.map(([name, value]) => `${name}=${value}`).join(", ");
        const prefix = call.trim() ? ", " : "";
        return source.slice(0, index) + prefix + addition + source.slice(index);
      }
    }
  }
  return source;
}
const pine = new PineTS(request.candles, request.symbol || "NQ", String(request.timeframe || "5"));
const mintick = Number(request.mintick) || 0.25;
pine._syminfo = {
  ticker: request.symbol || "NQ",
  tickerid: request.symbol || "NQ",
  root: request.symbol || "NQ",
  description: request.symbol || "NQ",
  type: "futures",
  currency: "USD",
  basecurrency: "USD",
  timezone: "America/New_York",
  mintick,
  minmove: 1,
  pricescale: Math.max(1, Math.round(1 / mintick)),
  pointvalue: Number(request.pointvalue) || 1,
  mincontract: 1,
};
try {
  const context = await pine.run(arm(String(request.source || "")));
  const plots = context.plots || {};
  const kept = [];
  for (const name of ["__labels__", "__labels_overlay__"]) {
    const entry = plots[name];
    const points = entry && Array.isArray(entry.data) ? entry.data : [];
    for (const point of points) {
      const value = Array.isArray(point.value) ? point.value : [];
      for (const label of value) {
        if (label && !label._deleted) kept.push({ x: label.x, text: String(label.text ?? "") });
      }
    }
  }
  process.stdout.write(JSON.stringify({ labels: kept, trades: (context.strategy?.closedtrades || []).length }));
} catch (error) {
  process.stdout.write(JSON.stringify({ error: String(error && error.message ? error.message : error) }));
  process.exitCode = 1;
}
