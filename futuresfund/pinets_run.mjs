import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const pinets = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "..",
  ".tools",
  "pinets",
  "node_modules",
  "pinets",
  "dist",
  "pinets.min.es.js",
);

// The desk runs a copy of the PineTS bundle with these changes, rebuilt whenever
// PineTS is reinstalled. A change whose code is no longer in the bundle is skipped.
const DESK_PATCHES = [
  {
    // PineTS drops the stop and limit of a strategy.exit placed on the same bar as
    // the reversal entry it belongs to. TradingView fills them: the POC Confluence
    // export stops out at 06:45 on 2026-09-04 on such an order.
    name: "reversal exit",
    from: "p._attachedAtReversal&&!p._isPersistent&&(p.limit!==void 0&&(S=void 0),p.stop!==void 0&&(v=void 0))",
    to: "!1",
  },
  {
    // hour(time, "America/New_York") built a new Intl.DateTimeFormat on every call.
    // A script that reads the day of each closed trade on each bar spent minutes
    // there. The formatter is kept per timezone and each answer per timestamp.
    name: "timezone formatter",
    from:
      'try{const n=new Intl.DateTimeFormat("en-US",{timeZone:e,year:"numeric",month:"numeric",day:"numeric",hour:"numeric",minute:"numeric",second:"numeric",weekday:"short",hour12:!1}).formatToParts(new Date(t)),',
    to:
      'try{const __h=globalThis.__deskTz||(globalThis.__deskTz={f:new Map,r:new Map}),__k=e+"|"+t,__c=__h.r.get(__k);if(__c)return{...__c};let __f=__h.f.get(e);__f||(__f=new Intl.DateTimeFormat("en-US",{timeZone:e,year:"numeric",month:"numeric",day:"numeric",hour:"numeric",minute:"numeric",second:"numeric",weekday:"short",hour12:!1}),__h.f.set(e,__f));const n=__f.formatToParts(new Date(t)),',
  },
  {
    name: "timezone answer",
    needs: "timezone formatter",
    from: 'return{year:s("year"),month:s("month"),day:s("day"),hour:a,minute:s("minute"),second:s("second"),dayOfWeek:l[o]??0}}catch{',
    to: 'const __o={year:s("year"),month:s("month"),day:s("day"),hour:a,minute:s("minute"),second:s("second"),dayOfWeek:l[o]??0};__h.r.size>2e5&&__h.r.clear(),__h.r.set(__k,__o);return{...__o}}catch{',
  },
  {
    // With process_orders_on_close, a stop or limit placed or moved on the bar's close
    // that the close has already crossed fills on that close, with slippage on a stop.
    // PineTS waited for the next open: the EMA BB Mean Reversion NQ trailing stop at
    // 10:30 on 2026-09-24 filled at 30580 on the next bar instead of 30579 at the close.
    // A position that goes flat this way cancels the exits placed while it was open.
    name: "exit crossed at the close",
    from: '}else i&&(a.category??"entry")==="entry"&&a.type==="market"&&(Hi(t,r),Vl(t,a,r,n,r));e.pending_orders=e.pending_orders.filter(a=>a.status==="pending"),Hi(t,r),Fl(t)}',
    to:
      '}else if(i&&a.category==="exit"&&a.trail_price===void 0&&a.trail_points===void 0&&(a.stop!==void 0||a.limit!==void 0)){' +
      "const o=e.opentrades.filter(p=>!a.from_entry||p.entry_id===a.from_entry);" +
      "if(o.length){const d=Math.sign(o[0].size),x=a.stop!==void 0&&(d>0?r<=a.stop:r>=a.stop),w=a.limit!==void 0&&(d>0?r>=a.limit:r<=a.limit);" +
      "if(x||w){const l=o.reduce((p,h)=>p+Math.abs(h.size),0);let c=l;a.qty&&a.qty>0?c=Math.min(a.qty,l):a.qty_percent&&a.qty_percent>0&&(c=as(t,l,a.qty_percent));" +
      'const u=x?Jr(t,-d,r):r;os(t,a.from_entry,c,u,n,{exitId:a.id,exitComment:x?a.comment_loss??a.comment:a.comment_profit??a.comment}),a.status="filled",a.fill_price=u,a.fill_bar=t.idx,a.fill_time=n,' +
      'e.opentrades.length===0&&e.pending_orders.forEach(q=>{q!==a&&q.status==="pending"&&q.category==="exit"&&q._placedWithPosition&&(q.status="cancelled")})}}}' +
      'else i&&(a.category??"entry")==="entry"&&a.type==="market"&&(Hi(t,r),Vl(t,a,r,n,r));e.pending_orders=e.pending_orders.filter(a=>a.status==="pending"),Hi(t,r),Fl(t)}',
  },
  {
    // A bar that opens past the stop fills the stop at the open, even when the same
    // bar later reaches the target. PineTS ordered the two only by the high and low.
    // The Day shift BOS 17k NQ 5m export stops out at the open of 19:35 on 2025-11-18
    // at 24534.5, where PineTS took the target at 24530.
    name: "exit past the open",
    from: 'if(se&&Te?ve=T?"profit":"loss":se?ve="profit":Te&&(ve="loss"),ve==="loss")',
    to: 'if(se&&Te?ve=((V!==void 0&&(w?r<=V:r>=V))?"loss":($!==void 0&&(w?r>=$:r<=$))?"profit":T?"profit":"loss"):se?ve="profit":Te&&(ve="loss"),ve==="loss")',
  },
  {
    // TradingView moves Open, High, Low, Close only when the open is closer to the high.
    // An open halfway between them goes to the low first. PineTS went to the high first:
    // the same export stops out at 06:25 on 2025-12-22, where PineTS took the target.
    name: "exit path on a tie",
    from: "const C=Math.abs(n-r)<=Math.abs(r-s),T=w?C:!C",
    to: "const C=Math.abs(n-r)<Math.abs(r-s),T=w?C:!C",
  },
  {
    name: "extreme path on a tie",
    from: "a=Math.abs(n-r)<=Math.abs(r-s);return i===1?!a:a",
    to: "a=Math.abs(n-r)<Math.abs(r-s);return i===1?!a:a",
  },
  {
    // ta.pivothigh and ta.pivotlow found the pivots of the whole history on every bar
    // and then read the current one, so a run took time with the square of its bars.
    // A one-year 2-minute run of a BOS script passed the 10-minute limit. This checks
    // only the bars around the current one, with the same comparisons, so every
    // value is the one PineTS gave before.
    name: "pivot at one bar",
    from: "function Cy(t,e,i){",
    to:
      "function __deskPivotAt(t,e,i,c,h){const z=Number.isInteger(c)&&c>=0&&c<t.length?NaN:void 0,d=c-(e+i);if(!(d>=0&&Number.isInteger(d)&&c<t.length))return z;" +
      "const s=t[c-i];if(s===void 0||isNaN(s))return z;" +
      "for(let o=1;o<=e;o++){const l=t[c-i-o];if(l===void 0||isNaN(l))break;if(h?l>s:l<s)return z}" +
      "for(let o=1;o<=i;o++){const l=t[c-i+o];if(l===void 0||isNaN(l))break;if(h?l>=s:l<=s)return z}" +
      "return s}function Cy(t,e,i){",
  },
  {
    name: "pivot high at one bar",
    needs: "pivot at one bar",
    from: "l=Cy(o,s,a),c=t.idx;return t.precision(l[c])",
    to: "c=t.idx;return t.precision(__deskPivotAt(o,s,a,c,!0))",
  },
  {
    name: "pivot low at one bar",
    needs: "pivot at one bar",
    from: "l=Iy(o,s,a),c=t.idx;return t.precision(l[c])",
    to: "c=t.idx;return t.precision(__deskPivotAt(o,s,a,c,!1))",
  },
  {
    // strategy.risk.allow_entry_in: TradingView uses an entry in the side it forbids to close
    // a position on the other side ("There will be no short entries, only exits from long").
    // PineTS cancelled that entry, so the position stayed open. The trend blends run each
    // strategy on its trend's side only with this rule (owner, 2026-11-21).
    name: "forbidden entry closes",
    from: 'function Vl(t,e,i,r,n){const s=t.strategy;if(m_(s,e)){e.status="cancelled";return}',
    to:
      'function Vl(t,e,i,r,n){const s=t.strategy;if(m_(s,e)){const __w=s.risk_rules&&s.risk_rules.allow_entry_in,__a=Kt(e.direction),__l=s.position_size;' +
      'if(!s.risk_halted&&__l!==0&&Math.sign(__l)!==__a&&(__w==="long"&&__a===-1||__w==="short"&&__a===1)){(e.type==="market"||e.type==="stop")&&(i=Jr(t,__a,i));' +
      '_i(t,Math.abs(__l),i,r,{exitId:e.id,exitComment:e.comment}),e.status="filled",e.fill_price=i,e.fill_bar=t.idx,e.fill_time=r;return}e.status="cancelled";return}',
  },
  {
    // An entry stop or limit the market is already past fills at the bar's open, as on
    // TradingView: a buy stop below the price, a sell stop above it, a buy limit above it,
    // a sell limit below it. PineTS filled it at its own price, even outside the bar. The
    // Bollinger + RSI Double Strategy PA 15m places stop=BBlower once the close is back
    // above the band; the library showed +$89k and TradingView -$12.9k. Its first short
    // sold at 1574.5 on 2025-12-12 10:15, a bar that opened at 1573 and never went above 1574.
    name: "entry past the open",
    from: '(f===1&&s<=u.limit-c||f===-1&&n>=u.limit+c)&&(p=!0,h=u.limit)}break;case"stop":if(u.stop!==void 0){const f=Kt(u.direction);(f===1&&n>=u.stop||f===-1&&s<=u.stop)&&(p=!0,h=u.stop)}break;',
    to: '(f===1&&s<=u.limit-c||f===-1&&n>=u.limit+c)&&(p=!0,h=f===1?Math.min(r,u.limit):Math.max(r,u.limit))}break;case"stop":if(u.stop!==void 0){const f=Kt(u.direction);(f===1&&n>=u.stop||f===-1&&s<=u.stop)&&(p=!0,h=f===1?Math.max(r,u.stop):Math.min(r,u.stop))}break;',
  },
  {
    // On the bar where a stop or limit entry fills part-way through, only the rest of the bar
    // can reach that trade's stop or target. PineTS read the whole bar: a long whose bar opened
    // under its stop, before the entry, was stopped at that open. NQ Evening Pull 5m bought at
    // 29863.25 at 19:25 on 2026-07-14 and was booked out at 29803, the bar's open, where the
    // 1-minute bars show the trade reaching its target at 20:20. (PineTS made this exception for
    // shorts only, and then dropped the stop for the whole bar.)
    // TradingView's path through a bar is Open, the nearer extreme, the other extreme, Close.
    // A stop entry fills while price moves the trade's way: the target can be reached on that
    // same move, and the stop only on a later move back, or by the close when the adverse
    // extreme came before the entry. A limit entry fills while price moves against the trade:
    // the stop comes first, and the target on a later move back or by the close. Both fill at
    // their own price, never at the open. An entry filled at the open keeps the whole bar.
    name: "exit on the entry bar",
    from:
      'const se=$!==void 0&&(e==="open"?w?r>=$:r<=$:w?n>=$+u:s<=$-u),Te=V!==void 0&&(e==="open"?w?r<=V:r>=V:w?s<=V:n>=V);let ve=null;',
    to:
      'let se=$!==void 0&&(e==="open"?w?r>=$:r<=$:w?n>=$+u:s<=$-u),Te=V!==void 0&&(e==="open"?w?r<=V:r>=V:w?s<=V:n>=V);' +
      'if(e==="intrabar"&&A.entry_bar_index===t.idx){const __p=A.entry_price,__k=w?(__p>Jr(t,1,r)?1:__p<r?2:0):(__p<Jr(t,-1,r)?1:__p>r?2:0);' +
      "if(__k){" +
      "if(__k===1){const __t=$!==void 0&&(w?n>=$+u:s<=$-u),__s=V!==void 0&&(T?(w?s<=V:n>=V):(w?a<=V:a>=V));" +
      '__t?F.push({qty:M,price:$,kind:"profit",tradeId:A.id}):__s&&O.push({qty:M,price:V,kind:"loss",tradeId:A.id})}' +
      "else{const __s=V!==void 0&&(w?s<=V:n>=V),__t=$!==void 0&&(T?(w?a>=$+u:a<=$-u):(w?n>=$+u:s<=$-u));" +
      '__s?O.push({qty:M,price:V,kind:"loss",tradeId:A.id}):__t&&F.push({qty:M,price:$,kind:"profit",tradeId:A.id})}' +
      "se=Te=!1}}let ve=null;",
  },
  {
    // A heartbeat from the bar loop, so the desk stops a backtest only when it stops moving,
    // not when a long one is still working through its bars. __deskBeat is set by --serve.
    name: "bar heartbeat",
    from: "for(let a=r;a<n;a++){if(e.idx=a,",
    to: "for(let a=r;a<n;a++){if((a&1023)===0&&globalThis.__deskBeat&&globalThis.__deskBeat(a,n),e.idx=a,",
  },
];
const DESK_VERSION = 9;

function deskBundle(original) {
  const patched = path.join(path.dirname(original), `pinets.desk${DESK_VERSION}.es.js`);
  try {
    if (fs.existsSync(patched) && fs.statSync(patched).mtimeMs >= fs.statSync(original).mtimeMs) return patched;
    let text = fs.readFileSync(original, "utf8");
    for (const item of DESK_PATCHES) {
      // A change that uses names another change declares goes in only when that one did.
      const needed = item.needs && DESK_PATCHES.find((other) => other.name === item.needs);
      if (needed && !text.includes(needed.to)) continue;
      if (text.split(item.from).length !== 2) {
        process.stderr.write(`PineTS changed: the ${item.name} code was not found, so that change is not made.\n`);
        continue;
      }
      text = text.replace(item.from, item.to);
    }
    const temporary = `${patched}.${process.pid}.tmp`;
    fs.writeFileSync(temporary, text);
    try {
      fs.renameSync(temporary, patched);
    } catch (error) {
      fs.rmSync(temporary, { force: true });
      if (!fs.existsSync(patched)) throw error;
    }
    return patched;
  } catch (error) {
    process.stderr.write(`The desk copy of PineTS could not be written (${error}), so the stock bundle runs.\n`);
    return original;
  }
}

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
        // Commission and slippage stay as the script sets them. TradingView
        // charts neither when strategy() leaves them out. Research copies get the
        // desk's standard costs before they reach here (strategy_team.ensure_costs).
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

function writeAside(...args) {
  process.stderr.write(`${args.map((item) => String(item)).join(" ")}\n`);
}
console.log = writeAside;
console.info = writeAside;
console.warn = writeAside;
console.error = writeAside;

const { PineTS } = await import(pathToFileURL(deskBundle(pinets)).href);

// ===== Higher timeframes for request.security =====
// PineTS asks its data source for every timeframe a script requests. A plain array of candles
// answered every timeframe with the chart's own bars, so a 60-minute request on a 15-minute chart
// read 15-minute bars. For a script that calls request.security, the desk gives PineTS a source
// that builds each higher timeframe from the chart's candles and the lead candles before the window,
// on the CME session clock: a session runs from 18:00 to 17:00 New York, intraday bars start every
// N minutes from 18:00 (60 on the hour, 240 at 18:00, 22:00, 02:00, 06:00, 10:00 and 14:00) and the
// last one ends at the 17:00 close. A day is one session, a week the sessions of one trading week,
// a month those of one month. The chart's own timeframe, and a lower one, get the chart's candles.
const SESSION_OPEN = 18 * 60;
const SESSION_LENGTH = 23 * 60;
const nyParts = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York",
  year: "numeric",
  month: "numeric",
  day: "numeric",
  hour: "numeric",
  minute: "numeric",
  hour12: false,
});

function nyClock(millis) {
  const parts = {};
  for (const part of nyParts.formatToParts(new Date(millis))) parts[part.type] = part.value;
  return {
    year: Number(parts.year),
    month: Number(parts.month),
    day: Number(parts.day),
    minute: (Number(parts.hour) % 24) * 60 + Number(parts.minute),
  };
}

// Minutes in a timeframe, or the calendar unit for days, weeks and months.
function frameOf(timeframe) {
  const match = /^(\d*)([a-zA-Z]?)$/.exec(String(timeframe ?? "").trim());
  if (!match || match[0] === "") return null;
  const count = match[1] === "" ? 1 : parseInt(match[1], 10);
  if (!(count >= 1)) return null;
  switch (match[2]) {
    case "":
      return { unit: "min", count, minutes: count };
    case "H":
    case "h":
      return { unit: "min", count: count * 60, minutes: count * 60 };
    case "S":
    case "s":
      return { unit: "sec", count, minutes: count / 60 };
    case "D":
    case "d":
      return { unit: "day", count, minutes: count * 1440 };
    case "W":
    case "w":
      return { unit: "week", count, minutes: count * 10080 };
    case "M":
      return { unit: "month", count, minutes: count * 43800 };
    case "m":
      return match[1] === "" ? { unit: "month", count: 1, minutes: 43800 } : { unit: "min", count, minutes: count };
    default:
      return null;
  }
}

// The trading date of a session: its 17:00 close falls on that calendar day.
function tradingDate(clock, sessionMinute, openMillis) {
  const next = nyClock(openMillis - sessionMinute * 60000 + 6 * 3600000);
  return { year: next.year, month: next.month, day: next.day };
}

function buildFrame(candles, frame) {
  const bars = [];
  let current = null;
  for (const candle of candles) {
    const clock = nyClock(candle.openTime);
    const sessionMinute = (clock.minute - SESSION_OPEN + 1440) % 1440;
    const sessionOpen = candle.openTime - sessionMinute * 60000;
    let key;
    let openTime;
    let closeTime;
    if (frame.unit === "min") {
      const start = Math.floor(sessionMinute / frame.count) * frame.count;
      key = `${sessionOpen}|${start}`;
      openTime = candle.openTime - (sessionMinute - start) * 60000;
      closeTime = openTime + Math.min(frame.count, SESSION_LENGTH - start) * 60000;
    } else {
      const date = tradingDate(clock, sessionMinute, candle.openTime);
      if (frame.unit === "day") {
        key = `${date.year}-${date.month}-${date.day}`;
      } else if (frame.unit === "week") {
        const utc = Date.UTC(date.year, date.month - 1, date.day);
        const monday = utc - ((new Date(utc).getUTCDay() + 6) % 7) * 86400000;
        key = `w${monday}`;
      } else {
        key = `${date.year}-${date.month}`;
      }
      openTime = sessionOpen;
      closeTime = sessionOpen + SESSION_LENGTH * 60000;
    }
    if (current && current.key === key) {
      current.high = Math.max(current.high, candle.high);
      current.low = Math.min(current.low, candle.low);
      current.close = candle.close;
      current.volume += candle.volume || 0;
      current.closeTime = Math.max(current.closeTime, closeTime);
      continue;
    }
    current = {
      key,
      open: candle.open,
      high: candle.high,
      low: candle.low,
      close: candle.close,
      volume: candle.volume || 0,
      openTime,
      closeTime,
    };
    bars.push(current);
  }
  // A multi-day frame (2D, 2W) joins that many of the one-unit bars.
  if (frame.unit !== "min" && frame.count > 1) {
    const joined = [];
    for (let index = 0; index < bars.length; index += frame.count) {
      const group = bars.slice(index, index + frame.count);
      joined.push({
        open: group[0].open,
        high: Math.max(...group.map((bar) => bar.high)),
        low: Math.min(...group.map((bar) => bar.low)),
        close: group[group.length - 1].close,
        volume: group.reduce((sum, bar) => sum + bar.volume, 0),
        openTime: group[0].openTime,
        closeTime: group[group.length - 1].closeTime,
      });
    }
    return joined;
  }
  return bars.map(({ key, ...bar }) => bar);
}

function deskSource(candles, lead, chartTimeframe) {
  const chart = frameOf(chartTimeframe);
  const built = new Map();
  return {
    async getMarketData(_symbol, timeframe) {
      const frame = frameOf(timeframe);
      if (!frame || !chart || frame.minutes <= chart.minutes) return candles;
      const key = `${frame.unit}${frame.count}`;
      if (!built.has(key)) built.set(key, buildFrame(lead.length ? lead.concat(candles) : candles, frame));
      return built.get(key);
    },
  };
}

const SECURITY_CALL = /request\s*\.\s*security\s*\(/;

// The values of the plots a request names by title (request.plots), one per bar, null where the plot has none.
// The Confluence researcher reads a strategy's entry signal on every bar this way (owner, 2026-12-14): the script
// plots the signal, so nothing has to be read back from its trades. A title the script does not plot is null.
function namedPlots(context, titles) {
  const plots = (context && context.plots) || {};
  const found = {};
  for (const title of titles) {
    const plot = plots[String(title)];
    found[String(title)] =
      plot && Array.isArray(plot.data)
        ? plot.data.map((point) => (point && Number.isFinite(point.value) ? point.value : null))
        : null;
  }
  return found;
}

// The closed trades of one script on these candles. Every run gets its own PineTS, so
// nothing one script sets is seen by the next. PineTS reads the candles and does not change them.
// With `extra` given and plots named in the request, extra.plots gets those plots' values.
async function closedTrades(request, candles, lead = [], extra = null) {
  const source = String(request.source || "");
  const data = SECURITY_CALL.test(source)
    ? deskSource(candles.slice(), Array.isArray(lead) ? lead : [], String(request.timeframe || "1"))
    : candles.slice();
  const pine = new PineTS(data, request.symbol || "ES", String(request.timeframe || "1"));
  const mintick = Number(request.mintick) || 0.25;
  pine._syminfo = {
    ticker: request.symbol || "ES",
    tickerid: request.symbol || "ES",
    root: request.symbol || "ES",
    description: request.symbol || "ES",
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
  const context = await pine.run(arm(source));
  if (extra && Array.isArray(request.plots)) extra.plots = namedPlots(context, request.plots);
  const strategy = context.strategy || {};
  return (strategy.closedtrades || []).filter((trade) => trade && trade.exit_time);
}

function reason(error) {
  return String(error && error.message ? error.message : error);
}

if (process.argv.includes("--serve")) {
  // One process for many backtests: Node and PineTS load once. Each request is one line
  // of JSON on stdin and each answer one line on stdout behind the marker. The candles of a
  // window are kept by key, so the next attempt on the same window sends only the script.
  const { createInterface } = await import("node:readline");
  const KEEP = 3;
  const kept = new Map();
  const answer = (value) => process.stdout.write(`@@desk ${JSON.stringify(value)}\n`);
  let queue = Promise.resolve();
  const serve = async (line) => {
    let request;
    try {
      request = JSON.parse(line);
    } catch (error) {
      process.stderr.write(`The desk sent a line that is not JSON: ${reason(error)}\n`);
      return;
    }
    const id = request.id;
    const key = request.key ? String(request.key) : "";
    let candles = Array.isArray(request.candles) ? request.candles : null;
    // The lead candles before the window come and are kept with the window's candles.
    let lead = Array.isArray(request.lead) ? request.lead : [];
    if (candles && key) {
      kept.delete(key);
      kept.set(key, { candles, lead });
      while (kept.size > KEEP) kept.delete(kept.keys().next().value);
    } else if (!candles && key && kept.has(key)) {
      const window = kept.get(key);
      candles = window.candles;
      lead = window.lead;
      kept.delete(key);
      kept.set(key, window);
    }
    if (!candles) {
      answer({ id, need: "candles" });
      return;
    }
    // Every few seconds the bar loop says how far it got. The write is synchronous, so a long
    // loop that never yields still gets it out.
    let last = 0;
    globalThis.__deskBeat = (bar, bars) => {
      const now = Date.now();
      if (now - last < 5000) return;
      last = now;
      try {
        fs.writeSync(1, `@@desk ${JSON.stringify({ id, beat: bar, of: bars })}
`);
      } catch {}
    };
    try {
      const extra = {};
      const trades = await closedTrades(request, candles, lead, extra);
      answer({ id, trades, ...extra });
    } catch (error) {
      answer({ id, error: reason(error) });
    } finally {
      globalThis.__deskBeat = undefined;
    }
  };
  const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
  lines.on("line", (line) => {
    if (!line.trim()) return;
    queue = queue.then(() => serve(line)).catch((error) => process.stderr.write(`${reason(error)}\n`));
  });
  // The desk is gone when stdin closes. The run in progress finishes first.
  lines.on("close", () => queue.finally(() => process.exit(0)));
  process.on("unhandledRejection", (error) => process.stderr.write(`Unhandled in PineTS: ${reason(error)}\n`));
} else {
  const request = JSON.parse(fs.readFileSync(0, "utf8"));
  try {
    const extra = {};
    const trades = await closedTrades(request, request.candles || [], request.lead || [], extra);
    process.stdout.write(JSON.stringify({ trades, ...extra }));
  } catch (error) {
    process.stdout.write(JSON.stringify({ error: reason(error) }));
    process.exitCode = 1;
  }
}
