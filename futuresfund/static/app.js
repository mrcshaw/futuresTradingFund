const state = {
  channel: "headquarters",
  roster: [],
  snapshot: { messages: [], agent_status: {}, reports: {}, run: null, activity: {} },
  book: { positions: [], orders: [], settings: {} },
  lab: { messages: [], trials: [], accepted: [], scrapped: [], status: "idle" },
  charts: [
    { id: "es-5m", contract: "ES1!", timeframe: "5m", follow: true },
    { id: "nq-5m", contract: "NQ1!", timeframe: "5m", follow: true },
    { id: "gc-5m", contract: "GC1!", timeframe: "5m", follow: true },
  ],
  chartId: "es-5m",
  chartData: null,
  libraryRows: [],
  engineId: "1",
  // The owner's table rule (2026-12-18): win rate first, then more trades, time last; a click on any heading re-sorts.
  librarySort: { key: "win_rate", dir: "desc" },
  untestedSort: { key: "win_rate", dir: "desc" },
  volumeClock: [],
  instruments: [],
  fullTest: null,
  paint: "",
};

const channelsEl = document.querySelector("#channels");
const feedEl = document.querySelector("#feed");
const floorEl = document.querySelector("#floor");
const titleEl = document.querySelector("#channel-title");
const teamEl = document.querySelector("#channel-team");
const roleEl = document.querySelector("#channel-role");
const pillEl = document.querySelector("#run-pill");
const holdBtn = document.querySelector("#hold-new");
const nowText = document.querySelector("#now-text");
const reportEl = document.querySelector("#report-body");
const stopBtn = document.querySelector("#stop");
const startBtn = document.querySelector("#start");

function money(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "$0.00";
  const sign = number < 0 ? "-" : "";
  return `${sign}$${Math.abs(number).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

// A result's dollars as the account sees them. A row counted on a micro ("trades_on") holds one-micro
// dollars and, in "sized", its profit and drawdown at the solved size ("3 MES"). Without "sized" its
// dollars are shown for one micro. A row on its own contract shows its own dollars and no size.
function atSize(row) {
  const item = row || {};
  const micro = Boolean(item.trades_on);
  const sized = (micro && item.sized) || {};
  const solved = micro && sized.net_profit != null;
  return {
    micro,
    size: !micro ? "" : solved ? (item.size || [item.micros, item.trades_on].filter((part) => part != null).join(" ")) : `1 ${item.trades_on}`,
    profit: solved ? sized.net_profit : (item.net_profit ?? null),
    drawdown: solved ? (sized.max_drawdown ?? null) : (item.max_drawdown ?? null),
  };
}

// A result as the TradingView Strategy Tester shows it for the script on the chart it ran on: the filed
// full-size figures for a row counted on a micro, the row's own dollars for a row on its own contract.
function fullSize(row) {
  const item = row || {};
  const full = item.full_size || {};
  if (item.trades_on) return { profit: full.net_profit ?? null, drawdown: full.max_drawdown ?? null };
  return { profit: item.net_profit ?? null, drawdown: item.max_drawdown ?? null };
}

// The average win and the average loss (a negative number) of a row, in the dollars the row shows (owner, 2026-12-09).
// A row that carries them (the weekly tables, from their trades) uses its own. A library row has only totals, so they
// are worked out from them: the net profit over the trades is p x W + (1 - p) x L, and the profit ratio is W / |L|
// (or the profit factor is p x W / ((1 - p) x |L|) when no ratio is stored).
function tradeAverages(row) {
  const item = row || {};
  if (item.average_win != null || item.average_loss != null) {
    return { win: item.average_win ?? null, loss: item.average_loss ?? null, rate: item.win_rate ?? null };
  }
  const profit = Number(fullSize(item).profit);
  const trades = Number(item.trades);
  const rate = Number(item.win_rate) / 100;
  if (item.net_profit == null && fullSize(item).profit == null) return { win: null, loss: null, rate: null };
  if (!Number.isFinite(profit) || !Number.isFinite(trades) || trades <= 0 || !Number.isFinite(rate)) return { win: null, loss: null, rate: null };
  const perTrade = profit / trades;
  if (rate >= 1) return { win: perTrade, loss: null, rate: 100 };
  if (rate <= 0) return { win: null, loss: perTrade, rate: 0 };
  let ratio = Number(item.profit_ratio);
  if (!Number.isFinite(ratio) || ratio <= 0) {
    const factor = Number(item.profit_factor);
    if (Number.isFinite(factor) && factor > 0) ratio = factor * (1 - rate) / rate;
  }
  if (!Number.isFinite(ratio) || ratio <= 0) return { win: null, loss: null, rate: rate * 100 };
  const edge = rate * ratio - (1 - rate);           // the average trade in average losses
  if (Math.abs(edge) < 1e-6) return { win: null, loss: null, rate: rate * 100 };
  const loss = perTrade / edge;                      // |L|
  if (!Number.isFinite(loss) || loss <= 0) return { win: null, loss: null, rate: rate * 100 };
  return { win: ratio * loss, loss: -loss, rate: rate * 100 };
}

// Expectancy from the averages: win rate x average win + loss rate x average loss (the loss is negative).
// With both averages it equals the net profit over the trades; without them it falls back to that.
function libraryExpectancy(row) {
  const { win, loss, rate } = tradeAverages(row);
  if (win != null && loss != null && rate != null) {
    const p = Number(rate) / 100;
    return p * Number(win) + (1 - p) * Number(loss);
  }
  const profit = Number(fullSize(row).profit);
  const trades = Number(row?.trades);
  if (row?.net_profit == null && fullSize(row).profit == null) return null;
  if (!Number.isFinite(profit) || !Number.isFinite(trades) || trades <= 0) return null;
  return profit / trades;
}

// 1R: what one trade risks on its own chart, the dollar stop times the contracts each entry trades. None without a stop.
function libraryRisk(row) {
  const item = row || {};
  const params = item.params || {};
  const stop = Number(item.stop_dollars ?? params.stop_dollars);
  if (!Number.isFinite(stop) || stop <= 0) return null;
  const contracts = Number(item.unit_contracts ?? params.trade_contracts);
  return stop * (Number.isFinite(contracts) && contracts >= 1 ? contracts : 1);
}

// The expectancy in R: what one trade makes on average over what it risks.
function libraryExpectancyR(row) {
  const expectancy = libraryExpectancy(row);
  const risk = libraryRisk(row);
  return expectancy == null || risk == null ? null : expectancy / risk;
}

function rMultiple(value) {
  const number = Number(value);
  if (value == null || !Number.isFinite(number)) return "";
  return `${number.toFixed(2)}R`;
}

function escapeHtml(text) {
  return String(text == null ? "" : text).replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    "\"": "&quot;",
    "'": "&#39;",
  }[ch]));
}

function tickClock() {
  const now = new Date();
  const time = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York",
    hour: "numeric",
    minute: "2-digit",
    second: "2-digit",
  }).format(now);
  const date = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York",
    weekday: "short",
    month: "short",
    day: "numeric",
  }).format(now);
  const clock = document.querySelector("#clock-time");
  const day = document.querySelector("#clock-date");
  if (clock) clock.textContent = `${time} ET`;
  if (day) day.textContent = `${date} · ${nextMeetingLine(now)}`;
}

function nextMeetingLine(now) {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York",
    weekday: "short",
    hour: "numeric",
    hourCycle: "h23",
  }).formatToParts(now);
  const weekday = parts.find((part) => part.type === "weekday")?.value;
  const hour = Number(parts.find((part) => part.type === "hour")?.value);
  if (weekday === "Sat") return "next meeting Sun 5:00pm";
  if (weekday === "Sun") return hour < 17 ? "next meeting Sun 5:00pm" : "next meeting Mon 8:00am";
  if (weekday === "Fri" && hour >= 17) return "next meeting Sun 5:00pm";
  if (hour < 8) return "next meeting 8:00am";
  if (hour < 17) return "next meeting 5:00pm";
  return "next meeting 8:00am";
}
tickClock();
window.addEventListener("resize", () => {
  if (state.channel === "chart" && state.chartData) {
    fitChartCanvas();
    drawCandles(state.chartData);
  }
  if (state.channel === "live") drawTradesChart();
});
setInterval(tickClock, 1000);
const STATUS_LABEL = { idle: "Idle", pending: "Waiting", working: "Working now", done: "Done", error: "Error" };

function initials(name) {
  return name.split(" ").map((part) => part[0]).slice(0, 2).join("");
}

function statusOf(name) {
  return state.snapshot.agent_status?.[name] || "idle";
}

function dutyList(agent) {
  if (Array.isArray(agent.responsibilities) && agent.responsibilities.length) return agent.responsibilities;
  return String(agent.role || "").split(/(?<=\.)\s+/).map((line) => line.trim()).filter(Boolean);
}

function hideAgentTip() {
  const tip = document.querySelector("#agent-tip");
  if (tip) tip.hidden = true;
}

function showAgentTip(button) {
  const tip = document.querySelector("#agent-tip");
  if (!tip || !button?.dataset.duties) return;
  let duties = [];
  try {
    duties = JSON.parse(decodeURIComponent(button.dataset.duties));
  } catch (error) {
    duties = [];
  }
  if (!duties.length) {
    hideAgentTip();
    return;
  }
  const name = button.dataset.name || "";
  tip.innerHTML = `<strong>${escapeHtml(name)}</strong><ul>${duties.map((line) => `<li>${escapeHtml(line)}</li>`).join("")}</ul>`;
  tip.hidden = false;
  const rect = button.getBoundingClientRect();
  const width = tip.offsetWidth;
  const height = tip.offsetHeight;
  let left = rect.right + 10;
  if (left + width > window.innerWidth - 8) left = Math.max(8, rect.left - width - 10);
  let top = rect.top;
  if (top + height > window.innerHeight - 8) top = Math.max(8, window.innerHeight - height - 8);
  tip.style.left = `${left}px`;
  tip.style.top = `${top}px`;
}

function renderChannels() {
  const hoveredName = agentTipButton?.dataset?.name || "";
  const groups = [{ team: "Floor", agents: [
    { name: "Headquarters", id: "headquarters", role: "Every desk, in one feed.", responsibilities: ["Every desk, in one feed", "Start, stop, and hold research from here"] },
    { name: "Active strategy", id: "active", role: "The strategies the floor trader and the quantitative trader execute.", responsibilities: ["Strategies the floor trader and the quantitative trader execute", "One strategy can trade an account from this page; the rest trade on paper"] },
    { name: "Strategy library", id: "library", role: "Runs are ordered by profit / drawdown and filed after a profitable five-year test. One-year runs wait until then.", responsibilities: ["Acceptance numbers and the micro limits live here", "Each run says what to trade: the signal chart and the micros", "A run is filed after a profitable five-year test", "One-year runs wait until then"] },
    { name: "Indicator library", id: "indicators", role: "Indicators every desk can build and test strategies from.", responsibilities: ["Indicators every desk can build from", "Strategies are tested from these indicators"] },
    { name: "Proving stages", id: "proving", role: "Each script's 7, 30, 90 and 365 day backtests.", responsibilities: ["A script moves to the next stage only after it passes this one", "Passed scripts can be opened and copied"] },
    { name: "Golden strategy", id: "golden", role: "How this desk trades.", responsibilities: ["The idea every researcher and strategy developer builds on", "The engine checks the script against its TradingView export"] },
    { name: "Research workflow Design", id: "workflow", role: "Every research step, agent, engine and file, live, with the settings that change how research runs.", responsibilities: ["Every step a script goes through, from the learning folder to the library", "Live engines, agents and proving counts on the map", "What each recent change did to profit, drawdown and trades", "Change the research settings and the queue order"] },
    { name: "Chart", id: "chart", role: "Candles for each futures contract.", responsibilities: ["Candles for each futures contract"] },
    { name: "Notifications", id: "notifications", role: "Who gets each kind of email: new strategies in the library, and strategies that won every trade for five days.", responsibilities: ["Set the addresses for each kind of notification", "New strategies added to the strategy library", "A strategy whose five most recent days with trades were all winners, with its name, timeframe and instrument"] },
    { name: "Live trades", id: "live", role: "The trades the TradingView scripts place on the prop accounts. Tracking only.", responsibilities: ["Each script trade on its chart with the live profit or loss", "Every account's positions and numbers", "The profit and drawdown of all the strategies combined", "Never sends an order"] },
    { name: "Weekly blends", id: "blends", role: "The Blend researcher's table: profitable backtested strategies run together, the most consistent blends first, sized for the 100k and 50k accounts.", responsibilities: ["The Blend researcher runs it on its own, every two hours", "Every blend of 2 to 4 instruments, one strategy on each, kept when every 2-week stretch made money", "Near misses tried again at other size mixes", "Consistency first: every week up, then the most weeks up", "Sized from one micro up to full-size contracts inside each account's limits", "Every start day tried against the account's trail"] },
    { name: "Weekly strategies", id: "singles", role: "The weekly blends one strategy at a time, by instrument: the version of each strategy that won the most last week, highest win rate first, then the most profit.", responsibilities: ["Every strategy that made money on its year, measured four ways on its latest bars", "The version that won the largest share of last week's trades is shown", "In for the week at 80% or more of at least 3 trades", "Pick an instrument from the dropdown", "Sized alone on the 50k and the 100k", "The last 2 and 4 weeks are gauges only"] },
    { name: "Market news", id: "news", role: "News that moves NQ, ES and gold, scored for impact, with what the market did after it.", responsibilities: ["FinancialJuice, Reuters, CNN, Yahoo Finance, the New York Times, CNBC, MarketWatch, ForexLive and the Fed", "An impact score from 0 to 10 for each story", "The move in NQ, ES and GC 5, 15 and 30 minutes after it", "Big moves, the 15 minutes before high-impact US events, and the emails"] },
    { name: "Win streaks", id: "streaks", role: "The Streak researcher's longest all-win runs on each instrument, and the Weekly strategies winning trade after trade right now.", responsibilities: ["Each instrument's top two: weeks in a row with every trade won, at least 2 trades a week, from 4 weeks up", "Values searched by the Streak researcher every four hours", "Winning trades in a row back from each strategy's newest trade", "The version the Weekly strategies tab shows", "Days on which every trade won; five sends the email", "Pick an instrument and the shortest streak shown"] },
    { name: "Confluence", id: "confluence", role: "The Confluence researcher's checklists: two to four strategies whose signals agree on a trade, judged on the bars its search never saw.", responsibilities: ["One script for each checklist: it enters when enough of its signals agree and none points the other way", "Chosen on the 90 days before the last four weeks, which is not a test", "Judged on the bars the search never saw, the script started cold as TradingView's date range does", "Held takes 10 unseen trades and a sure win rate over the line to beat", "Each chart's search is run again on shuffled days to see what luck alone finds"] },
    { name: "Evaluation blends", id: "evals", role: "The Evaluation researcher's table: blends sized to make +$6,000 within 30 days on a 100k evaluation, on a $3,500 or a $3,000 trail.", responsibilities: ["The Evaluation researcher runs it on its own, every two hours", "Every blend of 1 to 4 instruments, one strategy on each, screened for speed against the trail", "Sized inside the 100k contract limit for each trail", "Every start day tried: +$6,000 within 30 days passes", "The weekly blends stay for the live accounts"] },
    { name: "Long vs short", id: "sides", role: "The Trend researcher's report: what each strategy's longs and shorts made over the last 2, 4 and 8 weeks and the year, from reruns on the latest bars.", responsibilities: ["Every profitable backtested strategy rerun on its latest bars, each trade with its side", "Longs against shorts over 2, 4 and 8 weeks and the year", "The top weekly and evaluation blends at their sizes, split the same way", "Shows which strategies make their money on the short side lately"] },
    { name: "Trend blends", id: "trends", role: "The Trend researcher's blends that trade with the market trend: shorts in a down trend, longs in an up trend, both while ranging.", responsibilities: ["Reads each instrument's trend on the 1-hour chart or higher, adjustable", "Scores which trend indicator suits this desk's own trades", "Blends 1 to 4 instruments that trade with the trend, judged on recent weeks and the year", "The Trend column: Short, Long or Mixed"] },
    { name: "R&D", id: "rnd", role: "Research ideas, then the developer runs them.", responsibilities: ["Research ideas", "The developer runs them"] },
    { name: "Under the hood", id: "engine", role: "Two PineTS engines for every instrument, one per chart, and the creation engine.", responsibilities: ["ES, GC, NQ and YM each have a 5-minute and a 15-minute engine", "Engines 1 and 2 are ES, 3 and 5 GC, engine 4 is the creation engine, then 6 and 7 NQ, 8 and 9 YM", "Signals come from the full-size chart and the trades are counted on the micro", "The engines share a pool of worker processes", "Restart stops a hung engine", "Skip leaves the current script and takes the next one"] },
    { name: "Book", id: "book", role: "Prop positions and the orders the floor trader sent.", responsibilities: ["Prop positions", "Orders the floor trader sent"] },
  ] }];
  for (const agent of state.roster) {
    let group = groups.find((item) => item.team === agent.team);
    if (!group) {
      group = { team: agent.team, agents: [] };
      groups.push(group);
    }
    group.agents.push(agent);
  }
  channelsEl.innerHTML = groups.map((group) => `
    <div class="team-label">${group.team}</div>
    ${group.agents.map((agent) => {
      const key = ["headquarters", "book", "rnd", "engine", "active", "library", "indicators", "proving", "golden", "workflow", "confluence", "chart", "live", "blends", "singles", "streaks", "news", "evals", "sides", "trends", "notifications"].includes(agent.id) ? agent.id : agent.name;
      const active = state.channel === key;
      const dot = ["headquarters", "book", "rnd", "engine", "active", "library", "indicators", "proving", "golden", "workflow", "confluence", "chart", "live", "blends", "singles", "streaks", "news", "evals", "sides", "trends", "notifications"].includes(key) ? "" : `<span class="dot ${statusOf(agent.name)}"></span>`;
      const lines = state.snapshot.agent_logs?.[agent.name];
      const ownLine = lines && lines.length ? lines[lines.length - 1] : "";
      const taskText = ownLine || state.snapshot.agent_tasks?.[agent.name] || "";
      const model = agent.model ? `<small class="model">${escapeHtml(agent.model)}</small>` : "";
      const task = taskText ? `<small>${escapeHtml(taskText)}</small>` : "";
      const duties = encodeURIComponent(JSON.stringify(dutyList(agent)));
      return `<button class="channel ${active ? "active" : ""}" data-channel="${key}" data-team="${group.team}" data-name="${escapeHtml(agent.name)}" data-duties="${duties}" data-role="${escapeHtml(agent.role || "")}">${dot}<span># ${escapeHtml(agent.name.toLowerCase())}${model}${task}</span></button>`;
    }).join("")}
  `).join("");
  if (!hoveredName) return;
  const next = [...channelsEl.querySelectorAll("button.channel")].find((button) => button.dataset.name === hoveredName && button.matches(":hover"));
  if (!next) {
    agentTipButton = null;
    hideAgentTip();
    return;
  }
  agentTipButton = next;
  showAgentTip(next);
}

function messagesForChannel() {
  const messages = state.snapshot.messages || [];
  if (state.channel === "headquarters") return messages;
  return messages.filter((message) => message.author === state.channel || message.channel === state.channel);
}

function latestAgentLine(name) {
  const logs = state.snapshot.agent_logs?.[name];
  if (logs && logs.length) return logs[logs.length - 1];
  const task = state.snapshot.agent_tasks?.[name];
  return task || "Waiting.";
}

function renderLiveAgents() {
  const list = document.querySelector("#live-agent-list");
  if (!list) return;
  const agents = state.roster || [];
  const rows = agents.length ? agents : [{ name: "Desks" }];
  let sets = list.querySelectorAll(".ticker-set");
  if (sets.length !== 2) {
    const first = document.createElement("div");
    const second = document.createElement("div");
    first.className = "ticker-set";
    second.className = "ticker-set";
    second.setAttribute("aria-hidden", "true");
    list.replaceChildren(first, second);
    sets = list.querySelectorAll(".ticker-set");
  }
  sets.forEach((set) => {
    if (set.children.length !== rows.length) {
      set.replaceChildren(...rows.map(() => {
        const item = document.createElement("span");
        item.className = "ticker-item";
        const name = document.createElement("strong");
        const line = document.createElement("span");
        item.append(name, line);
        return item;
      }));
    }
    [...set.children].forEach((item, index) => {
      const agent = rows[index];
      item.querySelector("strong").textContent = agent.name;
      item.querySelector("span").textContent = ` — ${latestAgentLine(agent.name)}`;
    });
  });
}

function renderEngineRun(card, logs) {
  const text = (logs || []).slice(-6).join("\n");
  let line = card.querySelector(".hood-run");
  if (!text) {
    if (line) line.remove();
    return;
  }
  if (!line) {
    line = document.createElement("pre");
    line.className = "hood-run";
    card.querySelector(".hood-results").insertAdjacentElement("beforebegin", line);
  }
  if (line.textContent !== text) line.textContent = text;
}

function renderEngineResults(host, results) {
  if (!host) return;
  const rows = (results || []).slice(-20).reverse();
  const signature = JSON.stringify(rows);
  if (host.dataset.signature === signature) return;
  host.dataset.signature = signature;
  const table = document.createElement("table");
  table.className = "hood-result-table";
  const head = document.createElement("thead");
  const titles = document.createElement("tr");
  // Profit and drawdown are at the size in the Size column; a result with no size is on its own contract.
  ["Script", "Time", "Size", "Profit", "Drawdown", "Profit / drawdown", "Factor", "Trades", "Win"].forEach((label) => {
    const cell = document.createElement("th");
    cell.textContent = label;
    titles.append(cell);
  });
  head.append(titles);
  const body = document.createElement("tbody");
  if (!rows.length) {
    const empty = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 9;
    cell.className = "hood-result-empty";
    cell.textContent = "Waiting for a result.";
    empty.append(cell);
    body.append(empty);
  }
  rows.forEach((row) => {
    const line = document.createElement("tr");
    if (row.run != null) {
      line.className = "hood-result-open";
      line.title = "Open the script this run used";
      line.addEventListener("click", () => openScriptAt(`/api/engines/results/${encodeURIComponent(row.run)}/script`));
    }
    const shown = atSize(row);
    const profit = shown.profit == null ? NaN : Number(shown.profit);
    const profitCell = document.createElement("td");
    profitCell.textContent = Number.isFinite(profit) ? money(profit) : "";
    profitCell.className = Number.isFinite(profit) && profit < 0 ? "hood-loss" : "hood-gain";
    // The one-month aim (acceptance_rules.goal_ratio) is shown, never a rule: a result at or above it is marked.
    const aim = Number(state.book.acceptance_rules?.goal_ratio);
    const ratioCell = document.createElement("td");
    ratioCell.textContent = row.ratio == null ? "" : String(row.ratio);
    if (row.ratio != null && Number.isFinite(aim) && aim > 0 && Number(row.ratio) >= aim) ratioCell.className = "hood-goal";
    const cells = [
      row.script || "",
      row.time || "",
      shown.size,
      profitCell,
      shown.drawdown != null && Number.isFinite(Number(shown.drawdown)) ? money(shown.drawdown) : "",
      ratioCell,
      row.profit_factor == null ? "" : String(row.profit_factor),
      row.trades == null ? "" : String(row.trades),
      row.win_rate == null ? "" : `${row.win_rate}%`,
    ];
    cells.forEach((value) => {
      if (value instanceof Node) {
        line.append(value);
        return;
      }
      const cell = document.createElement("td");
      cell.textContent = value;
      line.append(cell);
    });
    body.append(line);
  });
  table.append(head, body);
  host.replaceChildren(table);
}

// The creation engine says so on its row. An older desk without the flag has it at engine 4.
function isCreationEngine(engine) {
  if (!engine) return false;
  if (engine.creation != null) return Boolean(engine.creation);
  return Number(engine.id) === 4;
}

function engineRoot(engine) {
  return String((engine && (engine.root || (!isCreationEngine(engine) && engine.instrument))) || "").toUpperCase();
}

// This engine's own instrument and chart: the per-instrument row, or the chart's row from an older desk.
function progressRow(report, engine) {
  const root = engineRoot(engine);
  const charts = report.charts || [];
  const own = root ? charts.find((item) => item.timeframe === engine.timeframe && String(item.root || "").toUpperCase() === root) : null;
  return own || (report.rows || []).find((item) => item.timeframe === engine.timeframe) || null;
}

function progressText(engine) {
  const report = state.lab && state.lab.progress;
  if (!report || !report.ready) return "Counting learning and created strategies.";
  const rows = report.rows || [];
  const attempt = attemptText(engine);
  if (!engine.timeframe || isCreationEngine(engine)) {
    // The creation engine shows every chart's progress, then the attempt of the draft or script it runs.
    const charts = rows.map((row) => `${row.timeframe} Learning ${row.learning_done}/${row.learning_total} · Created ${row.created_done}/${row.created_total}`).join(" · ");
    return charts ? `${charts}${attempt ? ` · ${attempt}` : ""}` : "Counting learning and created strategies.";
  }
  const row = progressRow(report, engine);
  if (!row) return "Counting learning and created strategies.";
  return `Learning ${row.learning_done}/${row.learning_total} · Created ${row.created_done}/${row.created_total}${attempt ? ` · ${attempt}` : ""}`;
}

// "attempt 12 of 100 · 7-day test": the attempt, the budget of the search it is in, and which test that search is.
function attemptText(engine) {
  const attempt = Number(engine.attempt) || 0;
  const limit = Number(engine.attempt_limit) || 0;
  const stage = Number(engine.stage) || 0;
  const test = stage === 365 ? "year" : stage ? `${stage}-day test` : "";
  if (!attempt && !test) return "";
  if (!attempt) return `${test}${limit ? ` · ${limit} attempts` : ""}`;
  return `attempt ${attempt}${limit ? ` of ${limit}` : ""}${test ? ` · ${test}` : ""}`;
}

function researcherText(engine) {
  const model = Number(engine.model_choices || 0);
  const search = Number(engine.search_choices || 0);
  const tried = Number(engine.rewrites_tried || 0);
  if (!model && !search && !tried) return "";
  return `Researcher chose ${model} · Search chose ${search} · Rewrites kept ${Number(engine.rewrites_kept || 0)} of ${tried}`;
}

function sourceText(engine) {
  const report = state.lab && state.lab.progress;
  if (!report || !report.ready || !engine.timeframe || isCreationEngine(engine)) return "";
  const row = progressRow(report, engine);
  if (!row) return "";
  const learningLeft = Number(row.learning_open ?? (row.learning_total - row.learning_done));
  const createdLeft = Number(row.created_open ?? (row.created_total - row.created_done));
  if (learningLeft > 0) return " · from the learning folder";
  if (createdLeft > 0) return " · from createdStrategies";
  return " · learning and createdStrategies are finished";
}

// The goal end of each engine's scale. The search steers by one number, profit / drawdown, whatever the boxes say.
function goalLabel() {
  return "Higher profit / drawdown";
}

// Before the first /api/lab read: 5m and 15m engines per instrument (engines 1-2 ES, 3 and 5 GC, 4 creation, 6-7 NQ, 8-9 YM, 10-11 MNQ, 12-13 MES, 14-15 M2K),
// then the 1h engines in their own block (16-22, in the same instrument order), then SI, CL and NG with their
// 5m, 15m and 1h engines together (23-31), as roster.ENGINE_DESKS lays them out.
const ENGINE_ROOTS = ["ES", "GC", "NQ", "YM", "MNQ", "MES", "M2K"];
const ENGINE_ADDED_ROOTS = ["SI", "CL", "HG", "MBT", "PA", "PL", "NG", "LE", "GF"];
const ENGINE_TIMEFRAMES = ["5m", "15m"];
const ENGINE_LATER_TIMEFRAMES = ["1h"];
const ENGINE_DEVELOPERS = { "5m": "5 min chart developer", "15m": "15 min chart developer", "1h": "1 hour chart developer" };

function fallbackEngines() {
  const rows = [];
  let id = 1;
  ENGINE_ROOTS.forEach((root) => {
    ENGINE_TIMEFRAMES.forEach((timeframe) => {
      if (id === 4) {
        rows.push({ id, developer: "Creation tester", timeframe: "", root: "", instrument: "", creation: true, system: "PineTS", busy: false, successes: 0, goal: 10, studying: false, study: "", logs: [] });
        id += 1;
      }
      rows.push({ id, developer: ENGINE_DEVELOPERS[timeframe], timeframe, root, instrument: root, creation: false, system: "PineTS", busy: false, logs: [] });
      id += 1;
    });
  });
  ENGINE_LATER_TIMEFRAMES.forEach((timeframe) => {
    ENGINE_ROOTS.forEach((root) => {
      rows.push({ id, developer: ENGINE_DEVELOPERS[timeframe], timeframe, root, instrument: root, creation: false, system: "PineTS", busy: false, logs: [] });
      id += 1;
    });
  });
  ENGINE_ADDED_ROOTS.forEach((root) => {
    ENGINE_TIMEFRAMES.concat(ENGINE_LATER_TIMEFRAMES).forEach((timeframe) => {
      rows.push({ id, developer: ENGINE_DEVELOPERS[timeframe], timeframe, root, instrument: root, creation: false, system: "PineTS", busy: false, logs: [] });
      id += 1;
    });
  });
  return rows;
}

// One row per instrument (its chart engines), in engine order, and the creation engine last.
function hoodGroup(grid, engine) {
  // The fixed root only: an older desk's rows have none, and their cards stay in one "Charts" row instead of moving with each run.
  const key = isCreationEngine(engine) ? "creation" : (String(engine.root || "").toUpperCase() || "chart");
  let group = grid.querySelector(`[data-group="${key}"]`);
  if (!group) {
    group = document.createElement("section");
    group.className = "hood-group";
    group.dataset.group = key;
    const title = document.createElement("h3");
    title.className = "hood-group-title";
    title.textContent = key === "creation" ? "Creation engine" : key === "chart" ? "Charts" : key;
    const row = document.createElement("div");
    row.className = "hood-row";
    group.append(title, row);
    grid.append(group);
  }
  return group.querySelector(".hood-row");
}

// The instruments the owner paused, from /api/research/instruments; their engines help the others.
let pausedRoots = new Set();

function engineHeading(engine) {
  if (isCreationEngine(engine)) return `Engine ${engine.id} · creation${engine.busy && engine.instrument ? ` · ${engine.instrument} ${engine.timeframe || ""}`.trimEnd() : ""}`;
  const root = engineRoot(engine);
  const base = `Engine ${engine.id}${root ? ` · ${root}` : ""}${engine.timeframe ? ` ${engine.timeframe}` : ""}`;
  // A paused instrument's engine studies another instrument's chart: say so, not only its own instrument.
  if (!root || !pausedRoots.has(root)) return base;
  const running = String(engine.instrument || "").toUpperCase();
  return `${base} · ${root} paused${engine.busy && running && running !== root ? `, helping ${running}` : ""}`;
}

function renderUnderTheHood() {
  const grid = document.querySelector("#hood-grid");
  if (!grid || state.channel !== "engine") return;
  const charts = { "5m": "5-minute", "15m": "15-minute" };
  const engines = (state.lab && state.lab.engines && state.lab.engines.length) ? state.lab.engines : fallbackEngines();
  const ordered = engines.slice().sort((a, b) => (isCreationEngine(a) - isCreationEngine(b)) || (Number(a.id) - Number(b.id)));
  const seen = new Set();
  const groups = new Set();
  ordered.forEach((engine) => {
    seen.add(String(engine.id));
    const row = hoodGroup(grid, engine);
    groups.add(row.parentElement.dataset.group);
    let card = grid.querySelector(`[data-engine="${engine.id}"]`);
    if (card && card.parentElement !== row) row.append(card);
    if (!card) {
      card = document.createElement("article");
      card.className = "hood-card";
      card.dataset.engine = String(engine.id);
      const header = document.createElement("header");
      const title = document.createElement("h3");
      const stateLabel = document.createElement("span");
      header.append(title, stateLabel);
      const who = document.createElement("p");
      who.className = "hood-who";
      const scale = document.createElement("div");
      scale.className = "hood-scale";
      const scaleLabels = document.createElement("div");
      scaleLabels.className = "hood-scale-labels";
      const opposite = document.createElement("span");
      opposite.textContent = "Opposite of the goal";
      const goalEnd = document.createElement("span");
      goalEnd.className = "hood-scale-goal";
      goalEnd.textContent = goalLabel();
      scaleLabels.append(opposite, goalEnd);
      const track = document.createElement("div");
      track.className = "hood-scale-track";
      const mark = document.createElement("span");
      mark.className = "hood-scale-mark";
      track.append(mark);
      const scaleNote = document.createElement("p");
      scaleNote.className = "hood-scale-note";
      scale.append(scaleLabels, track, scaleNote);
      const tools = document.createElement("div");
      tools.className = "hood-tools";
      const restart = document.createElement("button");
      restart.type = "button";
      restart.className = "hood-skip hood-restart";
      restart.textContent = "Restart";
      const skip = document.createElement("button");
      skip.type = "button";
      skip.className = "hood-skip";
      skip.textContent = "Skip";
      tools.append(restart, skip);
      const results = document.createElement("div");
      results.className = "hood-results";
      card.append(header, who, scale, tools, results);
      row.append(card);
    }
    const notice = String(engine.notice || "").trim();
    let alert = card.querySelector(".hood-alert");
    if (notice) {
      if (!alert) {
        alert = document.createElement("p");
        alert.className = "hood-alert";
        card.insertBefore(alert, card.firstChild);
      }
      alert.textContent = notice;
    } else if (alert) {
      alert.remove();
    }
    card.querySelector("h3").textContent = engineHeading(engine);
    const stateLabel = card.querySelector("header span");
    stateLabel.className = engine.busy ? "hood-state busy" : (notice ? "hood-state blocked" : "hood-state");
    stateLabel.textContent = engine.busy ? "Running" : (notice ? "Not backtesting" : (engine.studying ? "Studying" : "Idle"));
    const chart = isCreationEngine(engine) ? "creation" : (charts[engine.timeframe] || "chart");
    const script = engine.busy && engine.script ? ` · ${engine.script}` : "";
    card.querySelector(".hood-who").textContent = `${engine.system || "PineTS"} · ${engine.developer || "Developer"} · ${chart}${sourceText(engine)}${script}`;
    let progress = card.querySelector(".hood-progress");
    if (!progress) {
      progress = document.createElement("p");
      progress.className = "hood-progress";
      card.querySelector(".hood-who").insertAdjacentElement("afterend", progress);
    }
    progress.textContent = [engine.thinking, progressText(engine), researcherText(engine)].filter(Boolean).join(" · ");
    const running = Boolean(engine.studying || engine.busy);
    const successes = Number(engine.successes || 0);
    if (engine.busy) stateLabel.textContent = `Running · ${successes} successful`;
    else if (notice) stateLabel.textContent = "Not backtesting";
    else if (running) stateLabel.textContent = `Studying · ${successes} successful`;
    if (engine.thinking && !engine.busy) stateLabel.textContent = "Researching";
    const goalEnd = card.querySelector(".hood-scale-goal");
    if (goalEnd) goalEnd.textContent = goalLabel();
    const position = Math.max(0, Math.min(1, Number(engine.scale || 0)));
    const mark = card.querySelector(".hood-scale-mark");
    mark.style.left = `${position * 100}%`;
    const moveText = {
      closer: "Toward the goal",
      farther: "Away from the goal",
      flat: "No helpful change",
      start: "Starting point",
    }[engine.scale_move] || (notice ? "" : "Waiting for a result");
    const phase = engine.scale_phase ? ` · ${engine.scale_phase}` : "";
    card.querySelector(".hood-scale-note").textContent = `${moveText}${phase}`;
    const restart = card.querySelector(".hood-restart");
    restart.disabled = false;
    if (restart.dataset.sent !== "1") restart.textContent = "Restart";
    const skip = card.querySelector(".hood-skip:not(.hood-restart)");
    skip.disabled = false;
    if (skip.dataset.sent !== "1") skip.textContent = "Skip";
    renderEngineRun(card, engine.logs || []);
    renderEngineResults(card.querySelector(".hood-results"), engine.results || []);
  });
  grid.querySelectorAll("[data-engine]").forEach((card) => {
    if (!seen.has(card.dataset.engine)) card.remove();
  });
  grid.querySelectorAll("[data-group]").forEach((group) => {
    if (!groups.has(group.dataset.group)) group.remove();
  });
}

function renderFeed() {
  const pages = {
    headquarters: { name: "headquarters", team: "Floor", role: "Every desk, in one feed." },
    book: { name: "book", team: "Core Trading", role: "Prop positions and the orders the floor trader sent." },
    engine: { name: "under the hood", team: "Technology & Operations", role: "Two PineTS engines for every instrument, one per chart, and the creation engine. They share a pool of worker processes." },
    rnd: { name: "rnd", team: "Research", role: "Research ideas, then the developer runs them." },
    active: { name: "active", team: "Floor", role: "The strategies the floor trader and the quantitative trader execute." },
    library: { name: "strategy library", team: "Research", role: "A strategy is filed when the boxes are met at its solved size: signals on the full-size chart, orders on the micro. The lists are ordered by profit / drawdown." },
    indicators: { name: "indicator library", team: "Research", role: "Indicators every desk can build and test strategies from." },
    proving: { name: "proving stages", team: "Research", role: "Each script's 7, 30, 90 and 365 day backtests." },
    workflow: { name: "research workflow design", team: "Research", role: "Every research step, agent, engine and file, live. Click a step to see what really happens and change its settings." },
    chart: { name: "chart", team: "Floor", role: "Candles for each futures contract." },
    blends: { name: "weekly blends", team: "Floor", role: "The Blend researcher's blends of profitable backtested strategies: every 2-week stretch up, the most consistent first, sized for the 100k and 50k accounts. Apart from research." },
    news: { name: "market news", team: "Floor", role: "News that moves NQ, ES and gold, scored for impact, with the move after each story." },
    streaks: { name: "win streaks", team: "Floor", role: "The Weekly strategies winning trade after trade right now, the longest streak first." },
    confluence: { name: "confluence", team: "Floor", role: "Checklists where several strategies' signals agree on a trade, judged on the bars the search never saw." },
    evals: { name: "evaluation blends", team: "Floor", role: "The Evaluation researcher's blends for a 100k evaluation: +$6,000 within 30 days without touching the trail. The weekly blends stay for the live accounts." },
    singles: { name: "weekly strategies", team: "Floor", role: "The weekly blends one strategy at a time, by instrument: the strategy library for the market as it is now." },
    sides: { name: "long vs short", team: "Floor", role: "The Trend researcher's report: longs against shorts for every strategy and the top blends over the last 2, 4 and 8 weeks and the year." },
    trends: { name: "trend blends", team: "Floor", role: "The Trend researcher's blends that trade with each instrument's trend on the 1-hour chart or higher: shorts while it trends down, longs while it trends up, both while it ranges." },
    live: { name: "live trades", team: "Floor", role: "The trades the TradingView scripts place on the prop accounts. Tracking only: no order is sent from here." },
    notifications: { name: "notifications", team: "Floor", role: "Who gets each kind of email the desk sends." },
  };
  const current = pages[state.channel] || state.roster.find((agent) => agent.name === state.channel);
  const deskPage = ["book", "engine", "rnd", "active", "library", "indicators", "proving", "golden", "workflow", "confluence", "chart", "live", "blends", "singles", "streaks", "news", "evals", "sides", "trends", "notifications"].includes(state.channel);
  document.querySelector("#feed").hidden = deskPage;
  const callMeeting = document.querySelector("#call-meeting");
  if (callMeeting) callMeeting.hidden = state.channel !== "headquarters";
  const riskReview = document.querySelector("#risk-review");
  document.querySelector("main")?.classList.toggle("risk-open", state.channel === "Risk Manager");
  if (riskReview) {
    riskReview.hidden = state.channel !== "Risk Manager";
    if (state.channel === "Risk Manager") loadRiskSuggestions();
  }
  renderAccounts();
  renderAcceptance();
  document.querySelector("#book").hidden = state.channel !== "book";
  document.querySelector("#engine").hidden = state.channel !== "engine";
  document.querySelector("#rnd").hidden = state.channel !== "rnd";
  document.querySelector("#active").hidden = state.channel !== "active";
  document.querySelector("#library").hidden = state.channel !== "library";
  document.querySelector("#indicators").hidden = state.channel !== "indicators";
  if (state.channel === "indicators") ensureIndicators();
  document.querySelector("#proving").hidden = state.channel !== "proving";
  if (state.channel === "proving") ensureProving();
  document.querySelector("#golden").hidden = state.channel !== "golden";
  if (state.channel === "golden") ensureGolden();
  document.querySelector("#workflow").hidden = state.channel !== "workflow";
  if (state.channel === "workflow") ensureWorkflow();
  else window.workflowDesign?.hide();
  document.querySelector("#chart").hidden = state.channel !== "chart";
  if (state.channel === "chart") ensureChart();
  document.querySelector("#live-trades").hidden = state.channel !== "live";
  if (state.channel === "live") ensureTrades();
  document.querySelector("#notifications").hidden = state.channel !== "notifications";
  if (state.channel === "notifications") ensureNotifications();
  document.querySelector("#blends").hidden = state.channel !== "blends";
  if (state.channel === "blends") ensureBlends();
  document.querySelector("#singles").hidden = state.channel !== "singles";
  if (state.channel === "singles") ensureSingles();
  document.querySelector("#streaks").hidden = state.channel !== "streaks";
  document.querySelector("#confluence").hidden = state.channel !== "confluence";
  document.querySelector("#news").hidden = state.channel !== "news";
  if (state.channel === "news") ensureNews();
  if (state.channel === "streaks") ensureStreaks();
  if (state.channel === "confluence") ensureConfluence();
  document.querySelector("#evals").hidden = state.channel !== "evals";
  if (state.channel === "evals") ensureEvals();
  document.querySelector("#sides").hidden = state.channel !== "sides";
  document.querySelector("#trends").hidden = state.channel !== "trends";
  if (state.channel === "sides" || state.channel === "trends") ensureTrends();
  if (state.channel === "library") ensureLibrary().then(() => renderLibrary());
  renderActive();
  titleEl.textContent = `# ${(current && current.name) || state.channel.toLowerCase()}`;
  teamEl.textContent = current?.team || "Floor";
  roleEl.textContent = current?.role || "Every desk, in one feed.";

  const run = state.snapshot.run;
  const activity = state.snapshot.activity || {};
  const research = state.snapshot.research || "idle";
  const holdingNew = Boolean(state.snapshot.hold_new);
  const researching = research === "running" || research === "stopping";
  const studying = Boolean(activity.agent && activity.task);
  if (!researching) stopSent = false;
  stopBtn.hidden = false;
  startBtn.hidden = false;
  startBtn.disabled = research === "running";
  stopBtn.disabled = !researching;
  if (holdBtn) {
    holdBtn.textContent = holdingNew ? "Make new strategies" : "Hold new strategies";
    holdBtn.classList.toggle("held", holdingNew);
    holdBtn.setAttribute("aria-pressed", holdingNew ? "true" : "false");
    holdBtn.disabled = false;
  }
  renderMeeting(Boolean(run && run.status === "running" && (run.date === "8:00am" || run.date === "5:00pm")));
  if (research === "stopping") {
    pillEl.textContent = "Stopping";
    nowText.textContent = "Stopping the researchers.";
    stopBtn.disabled = true;
  } else if (holdingNew && research === "running") {
    pillEl.textContent = "Holding";
    nowText.textContent = "The strategy team is not writing a new strategy. Each chart finishes the learning folder, then studies createdStrategies.";
    stopBtn.disabled = false;
  } else if (run && run.status === "running" && (run.date === "8:00am" || run.date === "5:00pm")) {
    const spoken = meetingLines();
    const last = spoken[spoken.length - 1];
    pillEl.textContent = run.date;
    nowText.textContent = last
      ? `${last.author}: ${last.text}`
      : "The meeting is opening.";
  } else if (run && run.status === "running") {
    pillEl.textContent = `Working ${run.contract || run.ticker || ""}`;
    const who = activity.agent ? `${activity.agent} — ` : "";
    nowText.textContent = `${who}${activity.task || "Working"} · ${run.contract || run.ticker || ""}`;
  } else if (studying) {
    pillEl.textContent = "Working";
    nowText.textContent = `${activity.agent} — ${activity.task}`;
  } else if (run && run.status === "stopped") {
    const label = run.contract || run.ticker || "";
    pillEl.textContent = label ? `stopped · ${label}` : "stopped";
    nowText.textContent = `Stopped ${label}. The strategy was not changed.`;
  } else if (research === "stopped") {
    pillEl.textContent = "stopped";
    nowText.textContent = "Researchers stopped. The strategy was not changed.";
    stopBtn.disabled = false;
  } else if (run && run.status === "done") {
    pillEl.textContent = "done";
    nowText.textContent = "The last meeting finished. The engine page lists the tests the developer ran.";
  } else if (research === "running") {
    pillEl.textContent = "Working";
    nowText.textContent = activity.agent ? `${activity.agent} — ${activity.task}` : "The researchers are running the Pine scripts.";
    stopBtn.disabled = false;
  } else {
    pillEl.textContent = "Idle";
    nowText.textContent = "Press Start to run the Pine scripts.";
  }
  nowText.title = nowText.textContent;

  renderLiveAgents();
  renderUnderTheHood();
  const messages = messagesForChannel();
  feedEl.innerHTML = messages.slice(-80).map((message) => `
    <article class="msg ${message.kind || ""}">
      <div class="avatar">${initials(message.author || "S")}</div>
      <div>
        <header><strong></strong><time>${message.time || ""}</time><span class="kind">${message.kind || ""}</span></header>
        <p></p>
      </div>
    </article>
  `).join("");
  feedEl.querySelectorAll(".msg").forEach((node, index) => {
    const message = messages.slice(-80)[index];
    node.querySelector("strong").textContent = message.author || "System";
    node.querySelector("p").textContent = message.text || "";
  });
  const last = [...messages].reverse().find((message) => message.kind === "report" || message.kind === "decision");
  if (state.channel !== "headquarters" && state.channel !== "book") {
    const owned = state.snapshot.reports || {};
    const agent = state.roster.find((item) => item.name === state.channel);
    if (reportEl) reportEl.textContent = (agent && owned[agent.report]) || last?.text || "No report from this desk yet.";
  } else if (last && reportEl) {
    reportEl.textContent = last.text;
  }

  if (floorEl) {
    floorEl.innerHTML = state.roster.map((agent) => {
      const status = statusOf(agent.name);
      return `<span class="chip ${status}">${agent.name} · ${STATUS_LABEL[status] || status}</span>`;
    }).join("");
  }

  fillChatAgents();
  const desk = document.querySelector("#chat-agent")?.value || "Portfolio Manager";
  const chatLines = (state.snapshot.messages || []).filter((message) =>
    (message.channel === desk || message.author === desk) && (message.kind === "chat" || message.author === "You"));
  const shown = chatLines.slice(-6);
  document.querySelector("#chat-log").innerHTML = shown.map(() => `<p class="chat-line"><strong></strong><span></span></p>`).join("")
    || `<p class="chat-line">Write to a desk. They can hand one written report to another desk. Chat does not place an order.</p>`;
  document.querySelectorAll("#chat-log .chat-line").forEach((node, index) => {
    const message = shown[index];
    if (!message) return;
    node.querySelector("strong").textContent = message.author;
    node.querySelector("span").textContent = message.text;
  });
}

function loadRiskSuggestions() {
  const host = document.querySelector("#risk-suggestions");
  if (!host) return;
  const now = Date.now();
  if (host.dataset.loading === "1" || (host.dataset.at && now - Number(host.dataset.at) < 5000)) return;
  host.dataset.loading = "1";
  fetch("/api/risk-suggestions")
    .then((response) => response.json())
    .then((payload) => {
      host.dataset.at = String(Date.now());
      paintRiskSuggestions(payload.suggestions || []);
    })
    .catch(() => {
      host.textContent = "The suggestions could not be loaded.";
    })
    .finally(() => {
      host.dataset.loading = "0";
    });
}

function paintRiskSuggestions(rows) {
  const host = document.querySelector("#risk-suggestions");
  if (!host) return;
  const rank = { pending: 0, applied: 1, approved: 1, denied: 2 };
  rows = rows.slice().sort((left, right) => (rank[left.status] ?? 1) - (rank[right.status] ?? 1));
  if (!rows.length) {
    host.textContent = "No suggestion yet. The risk manager files one after it reads the last hour of completed backtests.";
    return;
  }
  host.innerHTML = rows.map((row) => `
    <article class="risk-card" data-id="${escapeHtml(row.id || "")}">
      <p></p>
      <p class="role"></p>
      <p class="role"></p>
    </article>
  `).join("");
  host.querySelectorAll(".risk-card").forEach((card, index) => {
    const row = rows[index];
    const lines = card.querySelectorAll("p");
    lines[0].textContent = row.proposed || "";
    lines[1].textContent = row.justification || "";
    const stats = row.stats || {};
    const labels = {
      hour_runs: "completed backtests",
      issue_runs: "with this problem",
      net_profit: "worst profit",
      max_drawdown: "worst drawdown",
      trades_per_year: "most trades a year",
      biggest_loser: "largest loss",
    };
    lines[2].textContent = Object.entries(labels)
      .filter(([key]) => stats[key] !== undefined && stats[key] !== null)
      .map(([key, label]) => `${label} ${stats[key]}`)
      .join(" · ");
    if (row.status === "applied" || row.status === "approved") {
      const note = document.createElement("p");
      note.className = "role";
      note.textContent = "Added to the research guide.";
      card.appendChild(note);
      return;
    }
    if (row.status === "denied") {
      const note = document.createElement("p");
      note.className = "role";
      note.textContent = "Denied. The research guide was not changed.";
      card.appendChild(note);
      return;
    }
    const actions = document.createElement("div");
    actions.className = "actions";
    const apply = document.createElement("button");
    apply.type = "button";
    apply.dataset.riskAction = "apply";
    apply.dataset.riskId = row.id || "";
    apply.textContent = "Apply";
    const deny = document.createElement("button");
    deny.type = "button";
    deny.className = "deny";
    deny.dataset.riskAction = "deny";
    deny.dataset.riskId = row.id || "";
    deny.textContent = "Deny";
    actions.append(apply, deny);
    card.appendChild(actions);
  });
}

document.querySelector("#risk-suggestions")?.addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-risk-action]");
  if (!button) return;
  const action = button.dataset.riskAction;
  button.disabled = true;
  const response = await fetch(`/api/risk-suggestions/${encodeURIComponent(button.dataset.riskId)}/${action}`, { method: "POST" });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    button.disabled = false;
    button.textContent = payload.detail || "Not saved";
    return;
  }
  const host = document.querySelector("#risk-suggestions");
  if (host) delete host.dataset.at;
  const guide = document.querySelector("#research-guide");
  if (guide) delete guide.dataset.at;
  loadRiskSuggestions();
});

function renderBook() {
  const settings = state.book.settings || {};
  const mode = document.querySelector("#mode");
  mode.textContent = settings.dry_run
    ? "Dry run: interval alerts are built and not sent"
    : "Live: interval alerts that match the strategy are sent";
  const accounts = (settings.accounts || []).join(", ") || "none yet";
  document.querySelector("#settings-note").textContent =
    `Configured accounts: ${accounts}. Each running strategy uses the account typed on headquarters. CrossTrade ${settings.crosstrade_configured ? "is configured" : "still needs a URL and key"}. `
    + `NinjaTrader confirmation ${settings.nt_configured ? "is configured" : "needs an API token"}. `
    + "TradingView calls /hooks/tradingview/YOUR_TOKEN on a public address. This machine's localhost is not reachable from TradingView.";
  const strategy = state.book.strategy;
  const card = document.querySelector("#strategy-card");
  const rows = strategy?.strategies || [];
  if (!strategy) {
    card.textContent = "No strategy yet. Upload a TradingView bar file with the account size and profit target.";
    document.querySelector("#strategy-list").innerHTML = "";
  } else {
    const active = rows.filter((item) => item.active).map((item) => item.title);
    const running = (state.book.running || []).map((item) => `${item.title} on ${item.account}`);
    const assigned = running.length ? `Running: ${running.join(", ")}. ` : "No strategy is running. ";
    if (!rows.length) {
      card.textContent = `${strategy.timeframe || ""} ${strategy.contract || ""}. ${assigned}${strategy.stance || ""} ${strategy.formula || ""}`.trim();
    } else {
      card.textContent = `${strategy.timeframe || ""} ${strategy.contract || ""}. ${assigned}`
        + `${rows.length} strategies tested. Active: ${active.join(", ") || "none"}. ${strategy.stance}.`;
    }
    document.querySelector("#strategy-list").innerHTML = rows.map((item) => {
      const backtest = item.backtest || {};
      return `<div class="strategy-row">
        <label><input type="checkbox" data-toggle="${item.id}" ${item.active ? "checked" : ""} ${item.proven ? "" : "disabled"} /> ${item.active ? "Live" : "Off"}</label>
        <strong>${item.title}</strong>
        <span>${item.proven ? "proven" : "not proven"}${item.recommended ? " · PM recommended" : ""}${item.accepted ? " · from R&D" : ""} · profit ${backtest.net_profit ?? ""} · drawdown ${backtest.max_drawdown ?? ""}${backtest.drawdown_limit ? ` / limit ${backtest.drawdown_limit}` : ""}</span>
        <button type="button" data-pine="${item.id}">Pine</button>
      </div>`;
    }).join("");
  }
  document.querySelector("#alert-sample").textContent =
`command=place;
account=${(state.book.running && state.book.running[0] && state.book.running[0].account) || "YOUR_ACCOUNT"};
strategy=${(state.book.running && state.book.running[0] && state.book.running[0].title) || "STRATEGY_NAME"};
instrument=${strategy?.contract || "ES1!"};
action={{strategy.order.action}};
qty={{strategy.order.contracts}};
order_type=market;
tif=day;
open={{open}};
high={{high}};
low={{low}};
price={{close}};
time={{time}};
timeframe={{interval}};
sync_strategy=true;
market_position={{strategy.market_position}};
prev_market_position={{strategy.prev_market_position}};
out_of_sync=flatten;`;
  const intervals = state.book.intervals || [];
  document.querySelector("#intervals tbody").innerHTML = intervals.map(() => `<tr><td></td><td></td><td></td><td></td><td></td><td></td></tr>`).join("")
    || `<tr><td colspan="6">No interval alerts yet.</td></tr>`;
  document.querySelectorAll("#intervals tbody tr").forEach((node, index) => {
    const row = intervals[index];
    if (!row) return;
    const cells = node.querySelectorAll("td");
    const result = row.sent ? "sent" : (row.reason || "");
    [row.time, row.price, row.action, row.held, row.target, result].forEach((value, i) => {
      cells[i].textContent = value ?? "";
    });
  });
  const trades = state.book.trades || [];
  document.querySelector("#trades tbody").innerHTML = trades.map(() => `<tr><td></td><td></td><td></td><td></td><td></td><td></td><td></td><td></td></tr>`).join("")
    || `<tr><td colspan="8">No closed trade yet.</td></tr>`;
  document.querySelectorAll("#trades tbody tr").forEach((node, index) => {
    const row = trades[index];
    if (!row) return;
    const cells = node.querySelectorAll("td");
    [row.time, row.account, row.instrument, row.side, row.qty, row.entry, row.exit, row.pnl].forEach((value, i) => {
      cells[i].textContent = value ?? "";
    });
  });
  const positions = state.book.positions || [];
  document.querySelector("#positions tbody").innerHTML = positions.map((row) => `
    <tr><td></td><td></td><td></td><td></td><td></td><td></td></tr>
  `).join("") || `<tr><td colspan="6">No open futures.</td></tr>`;
  document.querySelectorAll("#positions tbody tr").forEach((node, index) => {
    const row = positions[index];
    if (!row) return;
    const cells = node.querySelectorAll("td");
    [row.account, row.instrument, row.contracts, row.average_price ?? "", row.last_price ?? "", row.pnl ?? ""].forEach((value, i) => {
      cells[i].textContent = value;
    });
  });
  const orders = state.book.orders || [];
  document.querySelector("#orders tbody").innerHTML = orders.map(() => `<tr><td></td><td></td><td></td><td></td><td></td><td></td></tr>`).join("")
    || `<tr><td colspan="6">No orders yet.</td></tr>`;
  document.querySelectorAll("#orders tbody tr").forEach((node, index) => {
    const row = orders[index];
    if (!row) return;
    const cells = node.querySelectorAll("td");
    const result = row.sent ? "sent" : (row.dry_run ? "dry run" : row.reason);
    [row.time, row.account, row.instrument, row.rating, row.side || "", result].forEach((value, i) => {
      cells[i].textContent = value ?? "";
    });
  });
}

function paintKey() {
  const run = state.snapshot.run || {};
  return JSON.stringify({
    channel: state.channel,
    messages: (state.snapshot.messages || []).length,
    last: (state.snapshot.messages || []).at?.(-1)?.id,
    activity: state.snapshot.activity,
    research: state.snapshot.research,
    run: run.status,
    ticker: run.ticker,
    status: state.snapshot.agent_status,
    tasks: state.snapshot.agent_tasks,
    logs: state.snapshot.agent_logs,
    lab: `${state.lab.status}:${state.lab.attempts}:${(state.lab.trials || []).length}:${state.lab.running}`,
    engines: (state.lab.engines || []).map((engine) => `${engine.id}:${engine.busy}:${engine.studying ? 1 : 0}:${engine.thinking || ""}:${engine.model_choices || 0}:${engine.search_choices || 0}:${engine.rewrites_kept || 0}:${engine.successes || 0}:${(engine.results || []).length}:${engine.study || ""}:${(engine.logs || []).at?.(-1) || ""}`).join("|"),
    progress: ((state.lab.progress && state.lab.progress.rows) || []).map((row) => `${row.timeframe}:${row.learning_done}/${row.learning_total}:${row.created_done}/${row.created_total}`).join(","),
    orders: (state.book.orders || []).length,
    positions: (state.book.positions || []).length,
    lead: `${state.book.lead?.title || ""}:${state.book.lead?.net_profit ?? ""}:${state.book.lead?.timeframe || ""}`,
    leaders: (state.book.leaders || []).map((item) => `${item.id}:${item.net_profit}`).join(","),
    running: (state.book.running || []).map((item) => `${item.id}:${item.account}`).join(","),
    paper: (state.book.accounts || []).map((row) => `${row.account}:${row.pnl}:${row.equity}:${row.drawdown}`).join("|"),
    strategy: (state.book.strategy?.strategies || []).map((item) => `${item.id}:${item.active}`).join(","),
    intervals: state.book.interval_count,
    trader: `${state.book.account_trader?.on}:${state.book.account_trader?.strategy_id}`,
    executing: (state.book.executing || []).map((slot) => `${slot.id}:${slot.trader}:${slot.feed}:${slot.last_bar}:${slot.note}:${slot.trades}:${slot.position?.pnl ?? ""}:${slot.position?.stop ?? ""}:${slot.engine?.runs ?? ""}:${slot.engine?.pid ?? ""}`).join("|"),
    cards: (state.book.active_strategies || []).map((row) => `${row.id}:${row.locked}:${row.title}:${(row.text || "").length}`).join(","),
    acceptance: `${acceptanceStamp(state.book.strategy_acceptance || {})}:${state.book.acceptance_rules?.trades_per_week_floor ?? ""}:${state.book.acceptance_rules?.weeks_down_max ?? ""}:${state.book.acceptance_rules?.goal_ratio ?? ""}:${(state.book.acceptance_stages || []).map((bar) => `${bar.profit ?? ""}/${bar.min_trades ?? ""}`).join(",")}`,
  });
}

let refreshing = null;
let refreshAgain = false;

async function refresh() {
  if (refreshing) {
    refreshAgain = true;
    return refreshing;
  }
  refreshing = (async () => {
    try {
      do {
        refreshAgain = false;
        await refreshOnce();
      } while (refreshAgain);
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

async function refreshOnce() {
  const libraryTask = state.channel === "library" ? ensureLibrary() : null;
  const seenActive = activeEpoch;
  const [roster, snapshot, book, lab] = await Promise.all([
    fetch("/api/roster").then((response) => response.json()),
    fetch("/api/state").then((response) => response.json()),
    fetch("/api/book").then((response) => response.json()),
    fetch("/api/lab").then((response) => response.json()),
  ]);
  state.roster = roster.agents || [];
  state.snapshot = snapshot;
  if (seenActive !== activeEpoch) book.active_strategies = state.book.active_strategies;
  state.book = book;
  state.lab = lab;
  if (state.channel === "chart") ensureChart();
  if (state.channel === "live") ensureTrades();
  if (state.channel === "blends") ensureBlends();
  if (state.channel === "singles") ensureSingles();
  if (state.channel === "streaks") ensureStreaks();
  if (state.channel === "confluence") ensureConfluence();
  if (state.channel === "news") ensureNews();
  if (state.channel === "evals") ensureEvals();
  if (state.channel === "sides" || state.channel === "trends") ensureTrends();
  if (state.channel === "engine") loadChecks();
  if (state.channel === "indicators") ensureIndicators();
  if (state.channel === "proving") ensureProving();
  if (state.channel === "golden") ensureGolden();
  if (state.channel === "workflow") ensureWorkflow();
  if (libraryTask) await libraryTask;
  const key = paintKey();
  if (key === state.paint) return;
  state.paint = key;
  renderChannels();
  renderFeed();
  renderBook();
  renderLab();
}

// Owner, 2026-12-16: the top of the page shows the fund, not one account. Every account tracked on the Live
// trades page is added together: the start-of-day balance, today's closed and open P&L, the money now, and
// everything the tracked trades realized. The totals come from /api/script-trades (script_trades._funds).
const fundsState = { data: null, at: 0, busy: false };

// The same totals as script_trades._funds, for a desk still running code from before it.
function fundsFromAccounts(accounts) {
  const tracked = accounts.filter((row) => row.listed).length ? accounts.filter((row) => row.listed) : accounts;
  const priced = tracked.filter((row) => row.equity != null);
  const sum = (rows, pick) => Math.round(rows.reduce((total, row) => total + Number(pick(row) || 0), 0) * 100) / 100;
  return {
    accounts: tracked.length,
    without_balance: tracked.length - priced.length,
    start_of_day: priced.length ? sum(priced, (row) => row.equity - row.day_pnl - row.open_pnl + Number(row.open_fees || 0)) : null,
    closed_today: sum(tracked, (row) => row.day_pnl),
    open_pnl: sum(tracked, (row) => row.open_pnl),
    now: priced.length ? sum(priced, (row) => row.equity) : null,
    realized: sum(tracked, (row) => row.total_pnl),
    fees_today: sum(tracked, (row) => row.day_fees),
  };
}

async function loadFunds() {
  if (fundsState.busy || Date.now() - fundsState.at < 10000) return;
  fundsState.busy = true;
  try {
    const response = await fetch("/api/script-trades");
    if (response.ok) {
      const view = await response.json();
      fundsState.data = view.funds || fundsFromAccounts(view.accounts || []);
      fundsState.at = Date.now();
    }
  } catch (error) {
    // The next refresh tries again.
  } finally {
    fundsState.busy = false;
  }
  renderAccounts();
}

function renderAccounts() {
  const box = document.querySelector("#account-metrics");
  if (!box) return;
  loadFunds();
  const funds = fundsState.data;
  const stamp = JSON.stringify(funds);
  if (box.dataset.stamp === stamp && box.childElementCount) return;
  box.dataset.stamp = stamp;
  const figure = (label, value, tone = "") => `<div><p class="kicker">${escapeHtml(label)}</p><strong class="${tone}">${escapeHtml(value)}</strong></div>`;
  const plain = (value) => (value == null ? "—" : money(value));
  const signed = (value) => (value == null ? "—" : signedMoney(value));
  const count = funds ? `${funds.accounts} account${funds.accounts === 1 ? "" : "s"}${funds.without_balance ? `, ${funds.without_balance} without a balance` : ""}` : "Loading the accounts…";
  box.innerHTML = `
    <article class="account-card funds-card">
      <p class="kicker account-name">Total funds under management</p>
      <div class="account-figures funds-figures">
        ${figure("Start-of-day balance", plain(funds?.start_of_day))}
        ${figure("Closed P&L today", signed(funds?.closed_today), pnlClass(funds?.closed_today))}
        ${figure("Open P&L", signed(funds?.open_pnl), pnlClass(funds?.open_pnl))}
        ${figure("Now", plain(funds?.now))}
        ${figure("Realized", signed(funds?.realized), pnlClass(funds?.realized))}
      </div>
      <p class="open-trade">${escapeHtml(count)} · After fees${funds?.fees_today ? ` (${money(funds.fees_today)} today)` : ""} · Realized is every closed trade tracked on them</p>
    </article>`;
}

function fillChatAgents() {
  const select = document.querySelector("#chat-agent");
  if (!select || select.dataset.ready === "1" || !state.roster.length) return;
  select.innerHTML = state.roster.map((agent) => `<option value="${escapeHtml(agent.name)}">${escapeHtml(agent.name)}</option>`).join("");
  if ([...select.options].some((option) => option.value === "Portfolio Manager")) select.value = "Portfolio Manager";
  select.dataset.ready = "1";
}

function meetingLines() {
  return (state.snapshot.messages || []).filter((message) => message.kind === "speech" || message.kind === "report");
}

function renderMeeting(open) {
  const box = document.querySelector("#meeting-live");
  const lines = document.querySelector("#meeting-lines");
  if (!box || !lines) return;
  box.hidden = !open;
  if (!open) return;
  const spoken = meetingLines().slice(-8);
  lines.innerHTML = spoken.map(() => `<p><strong></strong> <span></span></p>`).join("")
    || "<p>The meeting is opening.</p>";
  lines.querySelectorAll("p").forEach((node, index) => {
    const message = spoken[index];
    if (!message) return;
    const strong = node.querySelector("strong");
    const span = node.querySelector("span");
    if (strong) strong.textContent = message.author || "";
    if (span) span.textContent = message.text || "";
  });
}

function renderChartTabs() {
  const tabs = document.querySelector("#chart-tabs");
  if (!tabs) return;
  tabs.innerHTML = state.charts.map((chart) => `
    <span class="chart-tab-wrap">
      <button type="button" class="chart-tab ${chart.id === state.chartId ? "active" : ""}" data-chart="${escapeHtml(chart.id)}">${escapeHtml(chart.contract)} ${escapeHtml(chart.timeframe)}</button>
      ${state.charts.length > 1 ? `<button type="button" class="chart-tab-close" data-close="${escapeHtml(chart.id)}" aria-label="Remove ${escapeHtml(chart.contract)} chart">×</button>` : ""}
    </span>
  `).join("");
  const select = document.querySelector("#chart-timeframe");
  const chart = state.charts.find((item) => item.id === state.chartId) || state.charts[0];
  if (select && chart && document.activeElement !== select) select.value = chart.timeframe;
}

let chartToken = 0;
let chartAt = 0;
let chartBusy = false;
let chartFlightKey = "";
let chartDraw = 0;

async function ensureChart() {
  renderChartTabs();
  const chart = state.charts.find((item) => item.id === state.chartId) || state.charts[0];
  if (!chart) return;
  const key = `${chart.contract}|${chart.timeframe}`;
  const same = state.chartData && state.chartData.contract === chart.contract && state.chartData.timeframe === chart.timeframe;
  if (!same) paintChartWaiting();
  if (same) scheduleChartDraw();
  if (chartBusy && chartFlightKey === key) return;
  if (same && Date.now() - chartAt < 8000) return;
  const token = ++chartToken;
  chartBusy = true;
  chartFlightKey = key;
  const query = `contract=${encodeURIComponent(chart.contract)}&timeframe=${encodeURIComponent(chart.timeframe)}`;
  try {
    const response = await fetch(`/api/chart?${query}&limit=1200`);
    const payload = await response.json().catch(() => ({}));
    if (token !== chartToken) return;
    if (!response.ok) {
      document.querySelector("#chart-readout").textContent = payload.detail || "The chart did not load.";
      return;
    }
    state.chartData = payload;
    chartAt = Date.now();
    scheduleChartDraw();
  } catch (error) {
    if (token !== chartToken) return;
    const readout = document.querySelector("#chart-readout");
    if (readout && !state.chartData) readout.textContent = "The chart did not load.";
  } finally {
    if (token === chartToken) chartBusy = false;
  }
}

function scheduleChartDraw() {
  const ticket = ++chartDraw;
  requestAnimationFrame(() => {
    if (ticket !== chartDraw || state.channel !== "chart") return;
    fitChartCanvas();
    if (state.chartData) drawCandles(state.chartData);
    else paintChartWaiting();
  });
}

function paintChartWaiting() {
  const canvas = document.querySelector("#chart-canvas");
  if (!canvas) return;
  fitChartCanvas();
  const context = canvas.getContext("2d");
  context.clearRect(0, 0, canvas.width, canvas.height);
  context.fillStyle = "#0d1117";
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.fillStyle = "#d5dde6";
  context.font = "16px Segoe UI, sans-serif";
  context.fillText("Loading candles…", 24, 40);
}

function fitChartCanvas() {
  const canvas = document.querySelector("#chart-canvas");
  const stage = document.querySelector(".chart-stage");
  const book = document.querySelector("#chart");
  if (!canvas || !stage || !book || book.hidden) return;
  const width = Math.max(320, Math.floor(stage.clientWidth || book.clientWidth || 320));
  let height = Math.floor(stage.clientHeight);
  if (height < 180) {
    const top = stage.getBoundingClientRect().top;
    const limit = Math.min(window.innerHeight - 28, book.getBoundingClientRect().bottom);
    height = Math.max(220, Math.floor(limit - top));
  }
  if (canvas.width !== width) canvas.width = width;
  if (canvas.height !== height) canvas.height = height;
}

function chartIndicators() {
  const chart = state.charts.find((item) => item.id === state.chartId) || state.charts[0];
  if (!chart) return { volume: true, macd: true, delta: true };
  if (!chart.indicators) chart.indicators = { volume: true, macd: true, delta: true };
  document.querySelectorAll("#chart-indicators input").forEach((box) => {
    const name = box.dataset.indicator;
    const available = (state.chartData?.indicators || []).includes(name);
    box.disabled = !available;
    box.checked = available && chart.indicators[name] !== false;
  });
  return chart.indicators;
}

function barMillis(timeframe) {
  const match = String(timeframe || "1m").match(/^(\d+)(m|h)$/);
  if (!match) return 60 * 1000;
  const count = Number(match[1]);
  return match[2] === "h" ? count * 60 * 60 * 1000 : count * 60 * 1000;
}

function gapLabel(minutes) {
  const whole = Math.max(1, Math.round(minutes));
  if (whole >= 60) {
    const hours = Math.floor(whole / 60);
    const rest = whole % 60;
    return rest ? `${hours}h ${rest}m` : `${hours}h`;
  }
  return `${whole}m`;
}

function withGaps(candles, timeframe) {
  const width = barMillis(timeframe);
  const items = [];
  let previous = null;
  candles.forEach((candle) => {
    const epoch = Date.parse(candle.t);
    if (previous != null && Number.isFinite(epoch) && epoch - previous > width * 1.5) {
      items.push({ kind: "gap", minutes: (epoch - previous) / 60000 });
    }
    items.push({ kind: "candle", candle });
    if (Number.isFinite(epoch)) previous = epoch;
  });
  if (previous != null && Date.now() - previous > width * 1.5) {
    items.push({ kind: "gap", minutes: (Date.now() - previous) / 60000 });
  }
  return items;
}

function chartCandles(payload) {
  return payload.candles || [];
}

function drawCandles(payload) {
  const canvas = document.querySelector("#chart-canvas");
  const readout = document.querySelector("#chart-readout");
  if (!canvas || !payload) return;
  try {
    drawCandlePlot(payload, canvas, readout);
  } catch (error) {
    const context = canvas.getContext("2d");
    context.fillStyle = "#0d1117";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.fillStyle = "#d5dde6";
    context.font = "16px Segoe UI, sans-serif";
    context.fillText("The chart could not be drawn.", 24, 40);
    if (readout) readout.textContent = "The chart could not be drawn.";
  }
}

// The first slot shown when the newest bar sits at the right edge.
function chartLatestStart(count, visible) {
  return Math.max(0, count - visible);
}

// The chart can be pulled left past the newest bar into empty future time, until only a quarter of it holds bars.
function chartMaxStart(count, visible) {
  const keep = Math.max(8, Math.round(visible * 0.25));
  return Math.max(chartLatestStart(count, visible), count - keep);
}

// Moves the chart to `start`. At or past the newest bar it follows new bars, keeping the empty space it was given.
function placeChart(chart, start) {
  const count = state.chartCount || 0;
  const visible = visibleCount(chart);
  const latest = chartLatestStart(count, visible);
  const next = Math.max(0, Math.min(chartMaxStart(count, visible), Math.round(start)));
  chart.start = next;
  chart.follow = next >= latest;
  chart.ahead = chart.follow ? next - latest : 0;
}

function drawCandlePlot(payload, canvas, readout) {
  const all = withGaps(chartCandles(payload), payload.timeframe);
  const chart = state.charts.find((item) => item.id === state.chartId) || state.charts[0];
  const visible = visibleCount(chart);
  const latestStart = chartLatestStart(all.length, visible);
  const maxStart = chartMaxStart(all.length, visible);
  let start = latestStart;
  if (chart) {
    if (chart.follow !== false) start = latestStart + (Number(chart.ahead) || 0);
    else start = chart.start || 0;
    start = Math.max(0, Math.min(maxStart, start));
    chart.start = start;
  }
  state.chartCount = all.length;
  syncChartScroll(maxStart, start);
  const candles = all.slice(start, start + visible);
  const context = canvas.getContext("2d");
  const width = canvas.width;
  const height = canvas.height;
  context.clearRect(0, 0, width, height);
  context.fillStyle = "#0d1117";
  context.fillRect(0, 0, width, height);
  if (!candles.length) {
    context.fillStyle = "#ddd";
    context.font = "16px Segoe UI, sans-serif";
    context.fillText(payload.note || "No candles.", 24, 40);
    if (readout) readout.textContent = payload.note || "";
    return;
  }
  const selected = chartIndicators();
  const panes = ["price"];
  if (selected.volume && (payload.indicators || []).includes("volume")) panes.push("volume");
  if (selected.macd && (payload.indicators || []).includes("macd")) panes.push("macd");
  if (selected.delta && (payload.indicators || []).includes("delta")) panes.push("delta");
  const pad = { top: 12, right: 78, bottom: 22, left: 8 };
  const plotW = width - pad.left - pad.right;
  const slot = plotW / visible;
  const weights = { price: 5, volume: 1.3, macd: 1.6, delta: 1.3 };
  const total = panes.reduce((sum, name) => sum + weights[name], 0);
  const usable = height - pad.top - pad.bottom - (panes.length - 1) * 8;
  let top = pad.top;
  const boxes = {};
  panes.forEach((name) => {
    const paneHeight = (usable * weights[name]) / total;
    boxes[name] = { top, height: paneHeight };
    top += paneHeight + 8;
  });
  context.strokeStyle = "#1e2a3a";
  context.fillStyle = "#8b98a5";
  context.font = "11px Segoe UI, sans-serif";
  const levels = chartLevels(payload, candles);
  const priceY = drawPrice(context, candles, payload.orders || [], boxes.price, slot, pad, width, levels.filter((level) => level.fits).map((level) => level.price));
  if (priceY) drawLevels(context, levels, priceY, boxes.price, pad, width);
  if (boxes.volume) drawHistogram(context, candles, boxes.volume, slot, pad, width, "v", "Volume");
  if (boxes.macd) drawMacd(context, candles, boxes.macd, slot, pad, width);
  if (boxes.delta) drawHistogram(context, candles, boxes.delta, slot, pad, width, "delta", "Volume delta");
  const latest = [...all].reverse().find((item) => item.kind === "candle");
  const first = candles.find((item) => item.kind === "candle");
  const lastDrawn = [...candles].reverse().find((item) => item.kind === "candle");
  context.fillStyle = "#8b98a5";
  if (first) context.fillText(first.candle.et, pad.left, height - 6);
  const empty = visible - candles.length;
  if (empty > 0 && latest) {
    // Empty future time to the right of the newest bar: a dotted line where it starts and the time at the edge.
    const edge = pad.left + candles.length * slot;
    context.strokeStyle = "rgba(139, 152, 165, 0.35)";
    context.setLineDash([2, 4]);
    context.beginPath();
    context.moveTo(edge, pad.top);
    context.lineTo(edge, height - pad.bottom);
    context.stroke();
    context.setLineDash([]);
    const tail = all[all.length - 1];
    const step = barMillis(payload.timeframe);
    const after = tail.kind === "gap" ? tail.minutes * 60000 : step;
    const ahead = Date.parse(latest.candle.t) + after + (empty - 1) * step;
    context.fillStyle = "#8b98a5";
    if (Number.isFinite(ahead)) context.fillText(easternStamp(ahead), width - pad.right - 112, height - 6);
    if (lastDrawn && edge - pad.left > 260) context.fillText(lastDrawn.candle.et, Math.max(pad.left + 130, edge - 112), height - 6);
  } else if (lastDrawn) {
    context.fillText(lastDrawn.candle.et, width - 180, height - 6);
  }
  state.chartSlot = slot;
  if (readout && latest) {
    const live = latest.candle.forming ? "  forming" : "";
    const hole = [...candles].reverse().find((item) => item.kind === "gap");
    const missing = hole ? `  no prices for ${gapLabel(hole.minutes)}` : "";
    readout.textContent = `${payload.contract} ${payload.timeframe}${live}  ${latest.candle.et} ET${candleFacts(latest.candle)}${missing}${levelFacts(payload.levels)}`;
  }
}

function easternStamp(epoch) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(new Date(epoch)).map((part) => [part.type, part.value]));
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}`;
}

// The 1-hour key levels the desk sent: at most a resistance above the price and a support below it.
// A level within one screen of the candles widens the price scale to show it; one further away is
// named at the top or bottom edge instead, so it does not squash the candles.
function chartLevels(payload, candles) {
  const found = payload.levels || {};
  const priced = candles.filter((item) => item.kind === "candle").map((item) => item.candle);
  if (!priced.length) return [];
  const low = Math.min(...priced.map((candle) => candle.l));
  const high = Math.max(...priced.map((candle) => candle.h));
  const span = Math.max(high - low, 1e-9);
  return [["resistance", "R", "#ef5350"], ["support", "S", "#26a69a"]]
    .filter(([side]) => found[side] && Number.isFinite(Number(found[side].price)))
    .map(([side, mark, color]) => {
      const price = Number(found[side].price);
      const fits = price <= high + span && price >= low - span;
      return { side, mark, color, price, fits, et: found[side].et };
    });
}

function drawLevels(context, levels, y, box, pad, width) {
  levels.forEach((level) => {
    const text = `${level.mark} ${level.price.toFixed(2)}`;
    if (!level.fits) {
      context.fillStyle = level.color;
      const where = level.side === "resistance" ? box.top + 12 : box.top + box.height - 4;
      context.fillText(`1h ${text} ${level.side === "resistance" ? "↑" : "↓"}`, width - pad.right - 110, where);
      return;
    }
    const yy = y(level.price);
    context.strokeStyle = level.color;
    context.lineWidth = 1.5;
    context.beginPath();
    context.moveTo(pad.left, yy);
    context.lineTo(width - pad.right, yy);
    context.stroke();
    context.lineWidth = 1;
    context.fillStyle = level.color;
    context.fillRect(width - pad.right + 2, yy - 8, 74, 16);
    context.fillStyle = "#fff";
    context.fillText(text, width - pad.right + 5, yy + 4);
  });
}

function levelFacts(levels) {
  if (!levels) return "";
  const parts = [];
  if (levels.resistance) parts.push(`resistance ${Number(levels.resistance.price).toFixed(2)}`);
  if (levels.support) parts.push(`support ${Number(levels.support.price).toFixed(2)}`);
  return parts.length ? `  1h ${parts.join("  ")}` : "";
}

function visibleCount(chart) {
  const count = Number(chart && chart.visible) || 140;
  return Math.max(24, Math.min(800, count));
}

function candleFacts(candle) {
  const parts = [
    `O ${candle.o}`,
    `H ${candle.h}`,
    `L ${candle.l}`,
    `C ${candle.c}`,
    `V ${candle.v}`,
  ];
  const extra = [
    ["MACD", candle.macd],
    ["Signal", candle.macd_signal],
    ["Hist", candle.macd_histogram],
    ["Delta", candle.delta],
    ["Delta %", candle.delta_pct],
    ["POC", candle.poc],
  ];
  extra.forEach(([label, value]) => {
    if (value == null || value === "") return;
    const number = Number(value);
    if (!Number.isFinite(number)) return;
    parts.push(`${label} ${number.toFixed(2)}`);
  });
  return `  ${parts.join("  ")}`;
}

function zoomChart(direction) {
  const chart = state.charts.find((item) => item.id === state.chartId);
  if (!chart || !state.chartData) return;
  const current = visibleCount(chart);
  const next = direction < 0 ? Math.max(24, Math.round(current * 0.7)) : Math.min(800, Math.round(current * 1.4));
  const end = (chart.start || 0) + current;
  chart.visible = next;
  placeChart(chart, end - next);
  drawCandles(state.chartData);
}

function syncChartScroll(max, start) {
  const bar = document.querySelector("#chart-scroll");
  if (!bar) return;
  bar.max = String(max);
  bar.value = String(Math.min(start, max));
  bar.disabled = max === 0;
}

function drawGap(context, index, slot, pad, box, minutes) {
  const x = pad.left + index * slot;
  context.fillStyle = "rgba(139, 152, 165, 0.16)";
  context.fillRect(x + 1, box.top, Math.max(2, slot - 2), box.height);
  context.fillStyle = "#c5d0dc";
  context.fillText(gapLabel(minutes), x + 3, box.top + 14);
}

// extra: prices that must fit on the scale too (the entry of an open trade). Returns the price-to-y function.
function drawPrice(context, candles, orders, box, slot, pad, width, extra = []) {
  const priced = candles.filter((item) => item.kind === "candle").map((item) => item.candle);
  if (!priced.length) return null;
  const fits = extra.filter((price) => Number.isFinite(price));
  const min = Math.min(...priced.map((candle) => candle.l), ...fits);
  const max = Math.max(...priced.map((candle) => candle.h), ...fits);
  const span = max - min || 1;
  const y = (price) => box.top + ((max - price) / span) * box.height;
  for (let step = 0; step <= 4; step += 1) {
    const price = min + (span * step) / 4;
    const yy = y(price);
    context.beginPath();
    context.moveTo(pad.left, yy);
    context.lineTo(width - pad.right, yy);
    context.stroke();
    context.fillText(price.toFixed(2), width - pad.right + 6, yy + 4);
  }
  candles.forEach((item, index) => {
    if (item.kind === "gap") {
      drawGap(context, index, slot, pad, box, item.minutes);
      return;
    }
    const candle = item.candle;
    const x = pad.left + index * slot + slot / 2;
    const up = candle.c >= candle.o;
    const bodyTop = y(Math.max(candle.o, candle.c));
    const bodyBottom = y(Math.min(candle.o, candle.c));
    const bodyX = x - Math.max(1, slot * 0.32);
    const bodyW = Math.max(2, slot * 0.64);
    const bodyH = Math.max(1, bodyBottom - bodyTop);
    context.strokeStyle = up ? "#26a69a" : "#ef5350";
    context.beginPath();
    context.moveTo(x, y(candle.h));
    context.lineTo(x, y(candle.l));
    context.stroke();
    context.fillStyle = context.strokeStyle;
    context.fillRect(bodyX, bodyTop, bodyW, bodyH);
    orders.filter((order) => order.t === candle.t).forEach((order) => {
      context.fillStyle = order.side === "BUY" ? "#26a69a" : "#ef5350";
      context.beginPath();
      context.arc(x, order.side === "BUY" ? y(candle.l) + 8 : y(candle.h) - 8, 3.5, 0, Math.PI * 2);
      context.fill();
    });
  });
  const last = priced[priced.length - 1];
  context.strokeStyle = "#787b86";
  context.setLineDash([3, 3]);
  context.beginPath();
  context.moveTo(pad.left, y(last.c));
  context.lineTo(width - pad.right, y(last.c));
  context.stroke();
  context.setLineDash([]);
  context.fillStyle = last.c >= last.o ? "#26a69a" : "#ef5350";
  context.fillRect(width - pad.right + 2, y(last.c) - 8, 70, 16);
  context.fillStyle = "#fff";
  context.fillText(Number(last.c).toFixed(2), width - pad.right + 6, y(last.c) + 4);
  return y;
}

function drawHistogram(context, candles, box, slot, pad, width, key, label) {
  const values = candles.filter((item) => item.kind === "candle").map((item) => Number(item.candle[key] || 0));
  if (!values.length) return;
  const peak = Math.max(...values.map((value) => Math.abs(value)), 1);
  const signed = values.some((value) => value < 0);
  const mid = box.top + box.height / 2;
  context.fillStyle = "#8b98a5";
  context.fillText(label, pad.left, box.top + 11);
  candles.forEach((item, index) => {
    if (item.kind === "gap") {
      drawGap(context, index, slot, pad, box, item.minutes);
      return;
    }
    const value = Number(item.candle[key] || 0);
    const x = pad.left + index * slot + slot * 0.2;
    const wide = Math.max(1, slot * 0.6);
    context.fillStyle = value >= 0 ? "#26a69a" : "#ef5350";
    if (!signed) {
      const barHeight = (value / peak) * (box.height - 16);
      context.fillRect(x, box.top + box.height - barHeight, wide, barHeight);
      return;
    }
    const barHeight = (Math.abs(value) / peak) * (box.height / 2 - 4);
    context.fillRect(x, value >= 0 ? mid - barHeight : mid, wide, barHeight);
  });
}

function drawMacd(context, candles, box, slot, pad, width) {
  const values = candles.filter((item) => item.kind === "candle").flatMap((item) => [Number(item.candle.macd || 0), Number(item.candle.macd_signal || 0), Number(item.candle.macd_histogram || 0)]);
  if (!values.length) return;
  const peak = Math.max(...values.map((value) => Math.abs(value)), 1);
  const y = (value) => box.top + box.height / 2 - (value / peak) * (box.height / 2 - 4);
  context.fillStyle = "#8b98a5";
  context.fillText("MACD 12 26 9", pad.left, box.top + 11);
  candles.forEach((item, index) => {
    if (item.kind === "gap") {
      drawGap(context, index, slot, pad, box, item.minutes);
      return;
    }
    const hist = Number(item.candle.macd_histogram || 0);
    const barHeight = Math.abs(y(hist) - y(0));
    const x = pad.left + index * slot + slot * 0.25;
    context.fillStyle = hist >= 0 ? "rgba(38,166,154,0.7)" : "rgba(239,83,80,0.7)";
    context.fillRect(x, Math.min(y(hist), y(0)), Math.max(1, slot * 0.5), barHeight);
  });
  drawLine(context, candles, slot, pad, y, "macd", "#2962ff");
  drawLine(context, candles, slot, pad, y, "macd_signal", "#ff6d00");
}

function drawLine(context, candles, slot, pad, y, key, color) {
  context.strokeStyle = color;
  context.beginPath();
  let started = false;
  candles.forEach((item, index) => {
    if (item.kind === "gap" || item.candle[key] == null) {
      started = false;
      return;
    }
    const x = pad.left + index * slot + slot / 2;
    const point = y(Number(item.candle[key]));
    if (!started) {
      context.moveTo(x, point);
      started = true;
    } else {
      context.lineTo(x, point);
    }
  });
  context.stroke();
}

function renderAccountRules() {
  const form = document.querySelector("#account-rules");
  if (!form || state.channel !== "headquarters") return;
  const rules = state.book.account_rules;
  if (!rules || form.dataset.editing === "1") return;
  const stamp = [rules.account, rules.size, rules.profit_target, rules.max_drawdown, rules.trailing, rules.max_contracts].join("|");
  if (form.dataset.stamp === stamp) return;
  form.dataset.stamp = stamp;
  form.account.value = rules.account || "";
  form.size.value = rules.size ?? "";
  form.profit_target.value = rules.profit_target ?? "";
  form.max_drawdown.value = rules.max_drawdown ?? "";
  form.trailing.checked = rules.trailing !== false;
  form.max_contracts.value = rules.max_contracts ?? "";
}

// The numbers and the boxes of the acceptance form, in the names book.strategy_acceptance saves them under.
// The bracket, the stop cap, the realised ratio and the shape box are the one-shot 2-to-1 rules (owner, 2026-12-18).
const ACCEPTANCE_NUMBERS = ["min_profit", "profit_factor", "win_rate", "min_trades", "risk_cap", "max_fall", "drawdown_times", "micro_commission", "max_micros", "bracket", "stop_cap", "realised", "active_days", "older_up"];
const ACCEPTANCE_BOXES = ["use_drawdown", "use_trades", "use_profit", "use_factor", "use_win_rate", "use_bracket", "use_stop_cap", "use_realised", "use_shape", "use_active_days", "use_older"];

function acceptanceStamp(rules) {
  return [...ACCEPTANCE_NUMBERS, ...ACCEPTANCE_BOXES].map((name) => rules[name]).join("|");
}

// Puts the saved acceptance into the form. A value the desk did not send (an older desk) leaves the box as it is.
function fillAcceptance(form, rules) {
  ACCEPTANCE_NUMBERS.forEach((name) => {
    if (form[name] && rules[name] != null) form[name].value = rules[name];
  });
  ACCEPTANCE_BOXES.forEach((name) => {
    if (form[name] && rules[name] != null) form[name].checked = rules[name] === true;
  });
}

function renderAcceptance() {
  const form = document.querySelector("#acceptance-rules");
  if (!form) return;
  const rules = state.book.strategy_acceptance;
  if (rules && form.dataset.editing !== "1") {
    const stamp = acceptanceStamp(rules);
    if (form.dataset.stamp !== stamp) {
      form.dataset.stamp = stamp;
      fillAcceptance(form, rules);
    }
  }
  // The pace line and the table read the form, so they follow the owner's typing even while editing.
  renderAcceptancePace(form);
}

const ACCEPTANCE_STAGE_DAYS = [7, 30, 90, 180, 365];

function wholeDollars(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "$0";
  const sign = number < 0 ? "-" : "";
  return `${sign}$${Math.abs(Math.round(number)).toLocaleString("en-US")}`;
}

function oneDecimal(value) {
  const shown = Number(value).toFixed(1);
  return shown.endsWith(".0") ? shown.slice(0, -2) : shown;
}

// The same formula as objective.stage_bars, on the values in the form: each test needs the profit and
// trade boxes times its sessions out of a 260-session year. The constants come from /api/book (acceptance_rules).
function acceptanceBars(form, constants = {}) {
  const sessions = constants.stage_sessions || { 7: 5, 30: 21, 90: 64, 365: 260 };
  const yearSessions = Number(constants.research_sessions) || 260;
  const least = Number(constants.min_trades_floor) || 4;
  const floorWeek = Math.max(0, Number(constants.trades_per_week_floor) || 0);
  const minProfit = Math.max(0, Number(form.min_profit.value) || 0);
  const minTrades = Math.max(0, Math.trunc(Number(form.min_trades.value) || 0));
  const useProfit = form.use_profit.checked;
  const useTrades = form.use_trades.checked;
  return ACCEPTANCE_STAGE_DAYS.map((days) => {
    const count = Number(sessions[days] ?? sessions[String(days)]) || (days * 5) / 7;
    const share = count / yearSessions;
    const library = useTrades ? Math.ceil(minTrades * share - 1e-9) : 0;
    const floorTrades = floorWeek > 0 ? Math.ceil(floorWeek * count / 5 - 1e-9) : 0;
    return {
      days,
      share,
      use_profit: useProfit,
      profit: useProfit ? minProfit * share : 0,
      min_trades: Math.max(library, Math.ceil(least * share - 1e-9), floorTrades),
    };
  });
}

function renderAcceptancePace(form) {
  if (!form) return;
  const constants = state.book.acceptance_rules || {};
  const weeks = Number(constants.weeks_per_year) || 52;
  // The saved boxes show the desk's own numbers (acceptance_stages, objective.stage_bars). While the
  // owner types, the same formula runs on the form.
  const sent = form.dataset.editing !== "1" && Array.isArray(state.book.acceptance_stages) ? state.book.acceptance_stages : [];
  const bars = acceptanceBars(form, constants).map((bar, index) => {
    const own = sent[index];
    if (!own || Number(own.days) !== bar.days) return bar;
    return { ...bar, use_profit: own.use_profit ?? bar.use_profit, profit: own.profit ?? bar.profit, min_trades: own.min_trades ?? bar.min_trades };
  });
  const [stage7, stage30, stage90, stage180, year] = bars;
  const minProfit = Math.max(0, Number(form.min_profit.value) || 0);
  const minTrades = Math.max(0, Math.trunc(Number(form.min_trades.value) || 0));
  const profitLine = form.querySelector('[data-pace="min_profit"]');
  if (profitLine) {
    const steady = `${wholeDollars(minProfit)} a year is ${wholeDollars(minProfit / 12)} a month at the solved size · 7-day test ${wholeDollars(minProfit * stage7.share)} · 30-day ${wholeDollars(minProfit * stage30.share)} · 90-day ${wholeDollars(minProfit * stage90.share)} · 180-day ${wholeDollars(minProfit * stage180.share)}`;
    profitLine.textContent = form.use_profit.checked ? steady : `Box off: every test needs a profit above $0. Checked, ${steady}`;
    profitLine.classList.toggle("is-off", !form.use_profit.checked);
  }
  const tradeLine = form.querySelector('[data-pace="min_trades"]');
  if (tradeLine) {
    const steady = `${minTrades} a year is about ${oneDecimal(minTrades / weeks)} a week · 7-day test ${stage7.min_trades} · 30-day ${stage30.min_trades} · 90-day ${stage90.min_trades} · 180-day ${stage180.min_trades}`;
    tradeLine.textContent = form.use_trades.checked ? steady : `Box off: the fewest trades are ${stage7.min_trades}, ${stage30.min_trades}, ${stage90.min_trades}, ${stage180.min_trades} and ${year.min_trades}.`;
    tradeLine.classList.toggle("is-off", !form.use_trades.checked);
  }
  const body = document.querySelector("#acceptance-stages tbody");
  if (!body) return;
  // The limits are the boxes; the weekly rule and the one-month aim come from the desk (acceptance_rules).
  const box = (name) => {
    const value = Number(form[name]?.value);
    return Number.isFinite(value) && value > 0 ? value : null;
  };
  const risk = box("risk_cap");
  const fall = box("max_fall");
  const micros = box("max_micros");
  const fee = Number(form.micro_commission?.value);
  const weeksDown = Number(constants.weeks_down_max);
  // The aim is sent for the saved drawdown box and moves with the one being typed.
  const aim = fall ? Number(constants.goal_ratio) * Number(constants.max_fall) / fall : NaN;
  const cells = (pick) => bars.map((bar) => `<td>${escapeHtml(pick(bar))}</td>`).join("");
  const same = (text) => `<td colspan="4" class="acceptance-same">${escapeHtml(text)}</td>`;
  const factor = Number(form.profit_factor.value);
  const winRate = Number(form.win_rate?.value);
  const rows = [
    ["Profit", cells((bar) => (bar.use_profit ? `above ${wholeDollars(bar.profit)}` : "above $0"))],
    ["Fewest trades", cells((bar) => String(bar.min_trades))],
    ["Risk on one trade", same(risk ? `At most ${wholeDollars(risk)} at the solved size, on every test: the stop and both commissions of one losing trade. Only a result whose one micro already risks more misses it.` : "Type a risk above $0.")],
    ["Drawdown", same(!form.use_drawdown.checked ? "Box off: no drawdown limit." : fall ? `At most ${wholeDollars(fall)} at the solved size, on every test. Only a result whose one micro already falls further misses it.` : "Type a drawdown above $0.")],
    ["Profit over drawdown", same(Number(form.drawdown_times?.value) > 0 ? `On the year, the profit at least ${form.drawdown_times.value} times the drawdown. Research ranks runs by the profit less ${form.drawdown_times.value} drawdowns.` : "0: off")],
    ["Profit factor", same(form.use_factor.checked ? `above ${Number.isFinite(factor) ? factor : "—"} on every test` : "Box off")],
    ["Win rate", same(form.use_win_rate?.checked ? `at least ${Number.isFinite(winRate) ? winRate : "—"}% of the trades winning, on every test` : "Box off")],
    // The one-shot 2-to-1 rules (owner, 2026-12-18). A form without the boxes (an older page) shows them off.
    ["Bracket", same(form.use_bracket?.checked ? `the target at least ${Number.isFinite(Number(form.bracket?.value)) ? Number(form.bracket.value) : "—"} times the stop, both fixed when the order is placed` : "Box off")],
    ["Stop cap", same(form.use_stop_cap?.checked ? `no stop above ${Number.isFinite(Number(form.stop_cap?.value)) ? wholeDollars(form.stop_cap.value) : "—"} on one full-size contract, a tenth on a micro` : "Box off")],
    ["Realised ratio", same(form.use_realised?.checked ? `the average win at least ${Number.isFinite(Number(form.realised?.value)) ? Number(form.realised.value) : "—"} times the average loss` : "Box off")],
    ["Trading days", same(form.use_active_days?.checked ? `entries on at least ${Number.isFinite(Number(form.active_days?.value)) ? Number(form.active_days.value) : "—"}% of the trading days (40 is 2 of every 5)` : "Box off")],
    ["Older years", same(form.use_older?.checked ? `made money in at least ${Number.isFinite(Number(form.older_up?.value)) ? Number(form.older_up.value) : "—"} of the 3 periods before the year, at the same settings` : "Box off")],
    ["Shape", same(form.use_shape?.checked ? `${shapeRuleText()}, no data hole inside the window` : "Box off")],
  ];
  if (Number.isFinite(weeksDown) && weeksDown > 0) {
    rows.push(["Losing weeks", cells((bar) => (bar.days >= 365 ? `at most ${oneDecimal(weeksDown)}% of the weeks` : "not checked"))]);
  }
  if (risk && fall && micros) {
    rows.push(["Size", same(`Solved for each result, not searched: the most micros that keep the risk on one trade at or under ${wholeDollars(risk)} and the drawdown at or under ${wholeDollars(fall)}, never more than ${Math.trunc(micros)}.${Number.isFinite(fee) && fee >= 0 ? ` Each micro pays ${money(fee)} a side.` : ""}`)]);
  }
  if (Number.isFinite(aim) && aim > 0) {
    rows.push(["One-month aim", same(`A profit / drawdown of ${oneDecimal(aim)} or more on the year, from each of four scripts, passes the evaluation in one month. It is shown, and it is not a rule.`)]);
  }
  const html = rows.map(([name, row]) => `<tr><th scope="row">${escapeHtml(name)}</th>${row}</tr>`).join("");
  if (body.innerHTML !== html) body.innerHTML = html;
}

function renderLeaders() {
  const list = document.querySelector("#leader-list");
  const status = document.querySelector("#leader-status");
  if (!list) return;
  const leaders = state.book.leaders || [];
  const running = state.book.running || [];
  if (status) {
    status.textContent = running.length
      ? running.map((row) => `${row.title} on ${row.account}`).join(" · ")
      : "No strategy is running.";
  }
  const stamp = `${leaders.map((row) => `${row.id}:${row.net_profit}`).join("|")}|${running.map((row) => `${row.id}:${row.account}`).join("|")}`;
  if (list.dataset.stamp === stamp) return;
  list.dataset.stamp = stamp;
  list.innerHTML = leaders.map((row) => {
    const live = running.find((item) => item.id === row.id);
    const account = live ? live.account : "";
    return `<article class="leader-card" data-id="${escapeHtml(row.id)}">
      <h3><button type="button" class="script-link" data-script="${escapeHtml(row.id)}">${escapeHtml(row.title)}</button></h3>
      <p>${escapeHtml(row.timeframe || "")} · profit ${money(row.net_profit)} · drawdown ${money(row.max_drawdown)} · ${row.trades ?? 0} trades${row.trades_per_day == null ? "" : ` · ${row.trades_per_day} a day`}</p>
      <p>${escapeHtml(row.charts || "")}</p>
      <label>Account <input data-account value="${escapeHtml(account)}" placeholder="Account name" maxlength="64" ${live ? "readonly" : ""} /></label>
      <button type="button" data-run="${live ? "stop" : "start"}">${live ? "Stop" : "Run"}</button>
      <pre class="alert-msg">${escapeHtml(strategyAlert(row.title, account))}</pre>
    </article>`;
  }).join("") || "<p>No strategy has finished green on two charts yet.</p>";
}

function setScriptMode(mode) {
  const modal = document.querySelector("#script-modal");
  const form = document.querySelector("#script-add-form");
  const body = document.querySelector("#script-body");
  modal.dataset.mode = mode;
  form.hidden = mode !== "add";
  document.querySelector("#script-save").hidden = mode !== "add";
  document.querySelector("#script-copy").hidden = mode === "add";
  document.querySelector("#script-delete").hidden = mode !== "library";
  body.readOnly = mode !== "add";
}

async function openStrategy(id, source, contract) {
  const modal = document.querySelector("#script-modal");
  const title = document.querySelector("#script-title");
  const body = document.querySelector("#script-body");
  const note = document.querySelector("#script-note");
  setScriptMode("view");
  modal.hidden = false;
  modal.dataset.loading = "1";
  modal.dataset.strategy = id || "";
  modal.dataset.contract = contract || "";
  title.textContent = "Strategy";
  body.value = "";
  note.textContent = "Loading the script.";
  const path = source === "library" ? "/api/library/" : source === "indicators" ? "/api/indicators/" : "/api/leaders/";
  const query = source === "library" && contract ? `?contract=${encodeURIComponent(contract)}` : "";
  const response = await fetch(`${path}${encodeURIComponent(id)}${query}`);
  const payload = await response.json().catch(() => ({}));
  delete modal.dataset.loading;
  if (!response.ok || !payload.pine) {
    note.textContent = payload.detail || "That script could not be opened.";
    return;
  }
  title.textContent = payload.title || "Strategy";
  body.value = payload.pine;
  note.textContent = "";
  if (source === "library") setScriptMode("library");
}

function openLibraryAdd() {
  const modal = document.querySelector("#script-modal");
  setScriptMode("add");
  modal.hidden = false;
  delete modal.dataset.loading;
  modal.dataset.strategy = "";
  modal.dataset.contract = "";
  document.querySelector("#script-title").textContent = "Add a strategy";
  document.querySelector("#script-body").value = "";
  document.querySelector("#script-add-title").value = "";
  document.querySelector("#script-add-timeframe").value = "";
  document.querySelector("#script-note").textContent = "Paste a Pine strategy. It stays on the shelf and on the one-year list until you delete it.";
  document.querySelector("#script-add-title").focus();
}

async function saveLibraryStrategy() {
  const note = document.querySelector("#script-note");
  const title = document.querySelector("#script-add-title").value.trim();
  const pine = document.querySelector("#script-body").value;
  if (!title || !pine.includes("strategy(")) {
    note.textContent = "Give it a name and a script that contains strategy().";
    return;
  }
  const response = await fetch("/api/library", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      title,
      contract: document.querySelector("#script-add-contract").value,
      timeframe: document.querySelector("#script-add-timeframe").value.trim(),
      pine,
    }),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    note.textContent = payload.detail || "The strategy was not added.";
    return;
  }
  closeStrategy();
  await ensureLibrary();
}

async function deleteLibrary(id, contract) {
  if (!id) return;
  const response = await fetch(`/api/library/${encodeURIComponent(id)}?contract=${encodeURIComponent(contract || "")}`, { method: "DELETE" });
  if (!response.ok) {
    const note = document.querySelector("#script-note");
    const payload = await response.json().catch(() => ({}));
    if (note && !document.querySelector("#script-modal").hidden) {
      note.textContent = payload.detail || "That strategy was not removed.";
    }
    return;
  }
  closeStrategy();
  await ensureLibrary();
}

function closeStrategy() {
  document.querySelector("#script-modal").hidden = true;
}

document.querySelector("#script-close").addEventListener("click", closeStrategy);
document.querySelector("#script-modal").addEventListener("click", (event) => {
  if (event.target.id === "script-modal") closeStrategy();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeStrategy();
});
document.querySelector("#library-add").addEventListener("click", openLibraryAdd);
document.querySelector("#script-add").addEventListener("click", openLibraryAdd);
document.querySelector("#script-save").addEventListener("click", saveLibraryStrategy);
document.querySelector("#script-delete").addEventListener("click", () => {
  const modal = document.querySelector("#script-modal");
  deleteLibrary(modal.dataset.strategy, modal.dataset.contract);
});
document.querySelector("#script-copy").addEventListener("click", async () => {
  const text = document.querySelector("#script-body").value;
  const note = document.querySelector("#script-note");
  if (document.querySelector("#script-modal").dataset.loading) {
    note.textContent = "The script is still loading.";
    return;
  }
  if (!text) {
    note.textContent = "There is no script to copy.";
    return;
  }
  const body = document.querySelector("#script-body");
  try {
    await navigator.clipboard.writeText(text);
    note.textContent = "Copied.";
    return;
  } catch (error) {
    body.focus();
    body.select();
  }
  let copied = false;
  try {
    copied = document.execCommand("copy");
  } catch (error) {
    copied = false;
  }
  note.textContent = copied ? "Copied." : "Select the script and copy it.";
});

function strategyAlert(title, account) {
  const safe = (value) => String(value || "").replace(/\\/g, "\\\\").replace(/"/g, "\\\"");
  return `{"account":"${safe(account || "YOUR_ACCOUNT")}","instrument":"ES1!","strategy":"${safe(title)}","action":"{{strategy.order.action}}","qty":{{strategy.order.contracts}},"order_type":"MARKET","tif":"DAY","destination":"tradovate","price":{{close}},"timeframe":"{{interval}}","time":"{{time}}"}`;
}

let indicatorsFetched = 0;
let indicatorRows = [];

// The Research workflow Design page lives in workflow.js. It reuses the data this loop already
// fetched, so the tab adds no /api/state, /api/lab or /api/book requests of its own.
function ensureWorkflow() {
  const design = window.workflowDesign;
  if (!design) return;
  design.feed({ snapshot: state.snapshot, lab: state.lab, book: state.book });
  design.show();
}

// The ledger keeps this many rows. A script still running a stage stays on the table.
const PROVING_LIMIT = 100;
let provingRows = [];
let provingFetched = 0;

async function ensureProving() {
  if (Date.now() - provingFetched < 10000) return;
  provingFetched = Date.now();
  try {
    const payload = await (await fetch("/api/proving")).json();
    const listed = payload.rows || [];
    let room = PROVING_LIMIT - listed.filter((row) => row.status === "testing").length;
    provingRows = listed.filter((row) => row.status === "testing" || room-- > 0);
  } catch (error) {
    return;
  }
  renderProving();
}

// The attempts a stage used of its budget: "37 of 100 attempts, best #12" on a pass, "100 attempts allowed" while testing.
function provingAttempts(row, days) {
  const passed = (row.passed || {})[String(days)] || {};
  const noted = (row.attempts || {})[String(days)] || {};
  const used = Number(passed.attempts_used ?? noted.used) || 0;
  const budget = Number(passed.attempt_budget ?? noted.budget) || 0;
  const best = Number(passed.best_attempt) || 0;
  if (!used && !budget) return "";
  if (!used) return `${budget} attempts allowed`;
  return `${used}${budget ? ` of ${budget}` : ""} attempts${best ? `, best #${best}` : ""}`;
}

function provingCell(row, days) {
  const passed = (row.passed || {})[String(days)];
  const attempts = provingAttempts(row, days);
  const spent = attempts ? `<small>${escapeHtml(attempts)}</small>` : "";
  if (passed) {
    // A pass counted on a micro shows its dollars at the solved size, and names that size.
    const shown = atSize(passed);
    const profit = shown.profit == null ? NaN : Number(shown.profit);
    const money = Number.isFinite(profit) ? `$${Math.round(profit).toLocaleString()}` : "Passed";
    const fall = shown.drawdown == null || !Number.isFinite(Number(shown.drawdown)) ? "?" : wholeDollars(shown.drawdown);
    const detail = `${shown.size ? `${shown.size} · ` : ""}${passed.trades ?? "?"} trades · drawdown ${fall}${shown.size ? " at that size" : ""}${passed.ratio == null ? "" : ` · profit / drawdown ${passed.ratio}`}`;
    return `<td><button type="button" class="proving-pass" data-proving="${escapeHtml(row.id)}" data-days="${days}" title="Open the best passing script">${escapeHtml(money)}</button><small>${escapeHtml(detail)}</small>${spent}</td>`;
  }
  if (row.stage === days && row.status === "testing") return `<td class="proving-now">Testing${spent}</td>`;
  if (row.stage === days && row.status === "failed") return `<td class="proving-fail" title="${escapeHtml(row.reason || "")}">Failed${spent}</td>`;
  if (row.stage === days && row.status === "stopped") return `<td class="proving-stop" title="${escapeHtml(row.reason || "")}">Stopped</td>`;
  return `<td class="proving-wait">—</td>`;
}

function renderProving() {
  const body = document.querySelector("#proving-table tbody");
  const empty = document.querySelector("#proving-empty");
  if (!body) return;
  const query = (document.querySelector("#proving-search")?.value || "").trim().toLowerCase();
  const show = document.querySelector("#proving-filter")?.value || "all";
  const rows = provingRows.filter((row) => {
    if (show === "testing" && row.status !== "testing") return false;
    if (show === "failed" && row.status !== "failed") return false;
    if (show === "stopped" && row.status !== "stopped") return false;
    if (show === "365" && !(row.passed || {})["365"]) return false;
    return !query || String(row.file || "").toLowerCase().includes(query);
  });
  body.innerHTML = rows.map((row) => `<tr>
      <td>${escapeHtml(row.file || "")}</td>
      <td>${escapeHtml(row.root || "")}</td>
      <td>${escapeHtml(row.timeframe || "")}</td>
      <td>${escapeHtml(row.label || "")}${(row.status === "stopped" || row.status === "failed") && row.reason ? `<small>${escapeHtml(row.reason)}</small>` : ""}</td>
      ${[7, 30, 90, 180, 365].map((days) => provingCell(row, days)).join("")}
      <td>${escapeHtml(row.updated || "")}</td>
    </tr>`).join("");
  if (empty) empty.textContent = rows.length ? "" : provingRows.length ? "No script matches." : "No script has started a stage yet. Rows appear as the charts start the 7-day stage.";
}

// Any strategy in the blend tables opens in the script modal to view or copy (owner, 2026-11-16).
// A trend blend member opens on its trend's side only (owner, 2026-11-21).
function openBlendScript(key, side) {
  return openScriptAt(`/api/weekly-blends/script?key=${encodeURIComponent(key)}${side ? `&side=${encodeURIComponent(side)}` : ""}`);
}

document.addEventListener("click", (event) => {
  const link = event.target.closest("[data-blend-script]");
  if (!link) return;
  event.preventDefault();
  openBlendScript(link.dataset.blendScript, link.dataset.blendSide || "");
});

function openProving(id, days) {
  return openScriptAt(`/api/proving/script?id=${encodeURIComponent(id)}&days=${encodeURIComponent(days)}`);
}

async function openScriptAt(url) {
  const modal = document.querySelector("#script-modal");
  const title = document.querySelector("#script-title");
  const body = document.querySelector("#script-body");
  const note = document.querySelector("#script-note");
  setScriptMode("view");
  modal.hidden = false;
  modal.dataset.loading = "1";
  title.textContent = "Strategy";
  body.value = "";
  note.textContent = "Loading the script.";
  const response = await fetch(url);
  const payload = await response.json().catch(() => ({}));
  delete modal.dataset.loading;
  if (!response.ok || !payload.pine) {
    note.textContent = payload.detail || "That script could not be opened.";
    return;
  }
  title.textContent = payload.title || "Strategy";
  body.value = payload.pine;
  note.textContent = payload.note || "";
}

document.querySelector("#proving-table").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-proving]");
  if (button) openProving(button.dataset.proving, button.dataset.days);
});
document.querySelector("#proving-filter").addEventListener("change", renderProving);
document.querySelector("#proving-search").addEventListener("input", renderProving);

let goldenData = { active: "", rows: [] };
let goldenFetched = 0;
let goldenTimer = 0;
let goldenWaiting = "";
let goldenWarning = "";

async function ensureGolden(force = false) {
  if (!force && Date.now() - goldenFetched < 10000) return;
  goldenFetched = Date.now();
  try {
    goldenData = await (await fetch("/api/golden")).json();
  } catch (error) {
    return;
  }
  renderGolden();
  const running = (goldenData.rows || []).some((row) => (row.check || {}).status !== "done");
  if (running && !goldenTimer) {
    goldenTimer = setTimeout(() => {
      goldenTimer = 0;
      ensureGolden(true);
    }, 2000);
  }
}

function goldenSignedMoney(value) {
  const amount = Number(value || 0);
  return `${amount < 0 ? "-" : ""}$${Math.abs(amount).toLocaleString()}`;
}

function goldenSummary(row) {
  const check = row.check || {};
  return `The engine ran this script on ${row.added_at || "the upload"}. ${check.matched} of ${check.covered} export trades match. `
    + `On those dates the export made ${goldenSignedMoney(check.export_profit)} and the engine made ${goldenSignedMoney(check.engine_profit)}. `
    + `The engine took ${check.extra} trades that are not in the export.`;
}

function goldenCheck(row) {
  const check = row.check || {};
  if (check.status !== "done") return `<span class="proving-now">Running the script</span>`;
  if (check.error) return `<span class="proving-fail">${escapeHtml(check.error)}</span>`;
  if (row.confirmed) return `<span class="proving-pass">Confirmed. ${escapeHtml(goldenSummary(row))}</span>`;
  return `<span class="proving-fail">Not confirmed. ${escapeHtml(goldenSummary(row))} The team still uses the idea.</span>`;
}

function goldenUnknownSignals(pine, csvText) {
  const lines = csvText.replace(/^\uFEFF/, "").split(/\r?\n/).filter(Boolean);
  const head = (lines.shift() || "").split(",");
  const column = head.indexOf("Signal");
  if (column < 0) return [];
  const names = new Set(lines.map((line) => (line.split(",")[column] || "").replace(/^"|"$/g, "").trim()));
  return [...names].filter((name) => name && name !== "Open" && !/^(Close |Margin call)/.test(name) && !pine.includes(name)).sort();
}

function renderGolden() {
  const body = document.querySelector("#golden-table tbody");
  if (!body) return;
  body.innerHTML = (goldenData.rows || []).slice().reverse().map((row) => {
    const standard = row.id === goldenData.active;
    return `<tr>
      <td>${escapeHtml(row.title || "")}${standard ? "<br><small>The standard now</small>" : ""}</td>
      <td>${escapeHtml(row.idea || "")}</td>
      <td>${escapeHtml(row.contract || "")} ${escapeHtml(row.timeframe || "")}</td>
      <td>${goldenCheck(row)}</td>
      <td>
        <button type="button" data-golden-view="${escapeHtml(row.id)}">Script</button>
        ${standard ? "" : `<button type="button" data-golden-use="${escapeHtml(row.id)}">Use</button>`}
        <button type="button" data-golden-remove="${escapeHtml(row.id)}">Remove</button>
      </td>
    </tr>`;
  }).join("");
  const empty = document.querySelector("#golden-empty");
  if (empty) empty.textContent = (goldenData.rows || []).length ? "" : "No golden strategy is set.";
  const waited = (goldenData.rows || []).find((row) => row.id === goldenWaiting);
  if (waited && (waited.check || {}).status === "done") {
    const check = waited.check;
    goldenWaiting = "";
    document.querySelector("#golden-note").textContent = `${check.error ? check.error : goldenSummary(waited)} ${goldenWarning}`.trim();
  }
}

async function addGolden() {
  const note = document.querySelector("#golden-note");
  const idea = document.querySelector("#golden-idea");
  const pine = document.querySelector("#golden-pine");
  const file = document.querySelector("#golden-export");
  if (!file.files.length) {
    note.textContent = "Add the CSV TradingView exported for this script.";
    return;
  }
  note.textContent = "Saving, then running the script against the export.";
  const exportText = await file.files[0].text();
  const unknown = goldenUnknownSignals(pine.value, exportText);
  goldenWarning = unknown.length
    ? `The export has signal names this script never uses: ${unknown.join(", ")}. TradingView takes those names from the script that made the trades, so this export came from a different script.`
    : "";
  const response = await fetch("/api/golden", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ idea: idea.value, pine: pine.value, export_name: file.files[0].name, export_text: exportText }),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    note.textContent = payload.detail || "That strategy could not be saved.";
    return;
  }
  note.textContent = `Saved. The engine is running the script now. ${goldenWarning}`.trim();
  goldenWaiting = payload.id || "";
  idea.value = "";
  pine.value = "";
  file.value = "";
  ensureGolden(true);
}

document.querySelector("#golden-add").addEventListener("click", addGolden);
document.querySelector("#golden-table").addEventListener("click", async (event) => {
  const view = event.target.closest("button[data-golden-view]");
  if (view) {
    const row = (goldenData.rows || []).find((item) => item.id === view.dataset.goldenView);
    setScriptMode("view");
    document.querySelector("#script-modal").hidden = false;
    document.querySelector("#script-title").textContent = row?.title || "Strategy";
    document.querySelector("#script-body").value = row?.pine || "";
    document.querySelector("#script-note").textContent = "";
    return;
  }
  const use = event.target.closest("button[data-golden-use]");
  const gone = event.target.closest("button[data-golden-remove]");
  if (use) await fetch(`/api/golden/${encodeURIComponent(use.dataset.goldenUse)}/activate`, { method: "POST" });
  if (gone) await fetch(`/api/golden/${encodeURIComponent(gone.dataset.goldenRemove)}`, { method: "DELETE" });
  if (use || gone) ensureGolden(true);
});

async function ensureIndicators() {
  if (Date.now() - indicatorsFetched < 10000) return;
  indicatorsFetched = Date.now();
  try {
    const payload = await (await fetch("/api/indicators")).json();
    indicatorRows = payload.indicators || [];
  } catch (error) {
    return;
  }
  renderIndicators();
}

function renderIndicators() {
  const body = document.querySelector("#indicators-table tbody");
  if (!body) return;
  const query = (document.querySelector("#indicators-search")?.value || "").trim().toLowerCase();
  const kind = document.querySelector("#indicators-kind")?.value || "all";
  const rows = indicatorRows.filter((row) => {
    if (kind !== "all" && (kind === "built-in") !== (row.kind === "built-in")) return false;
    if (!query) return true;
    return `${row.name} ${row.summary || ""} ${(row.scripts || []).join(" ")}`.toLowerCase().includes(query);
  });
  body.innerHTML = rows.map((row) => {
    const scripts = row.scripts || [];
    const used = scripts.length ? `${scripts.length}: ${escapeHtml(scripts.slice(0, 3).join(", "))}${scripts.length > 3 ? ", …" : ""}` : "Not used yet";
    return `<tr data-indicator="${escapeHtml(row.id)}">
      <td>${escapeHtml(row.name)}</td>
      <td>${escapeHtml(row.kind)}</td>
      <td>${escapeHtml(row.summary || "")}</td>
      <td>${used}</td>
      <td>${row.engine ? "Yes" : "Not yet"}</td>
      <td>${escapeHtml(row.added_by || "")}${row.added_at ? ` · ${escapeHtml(row.added_at)}` : ""}</td>
    </tr>`;
  }).join("");
  const empty = document.querySelector("#indicators-empty");
  if (empty) empty.textContent = rows.length ? `${rows.length} of ${indicatorRows.length} indicators.` : "No indicator matches.";
}

// A side table's rows from a route another part of the desk serves. A 404 means the route's module is not on this
// desk ({missing: true}); any other failure carries what went wrong ({failed: "HTTP 500"}), so the table can say
// which instead of breaking the page.
async function fetchRows(url) {
  try {
    const response = await fetch(url);
    if (response.status === 404) return { missing: true };
    if (!response.ok) return { failed: `HTTP ${response.status}` };
    return await response.json();
  } catch (error) {
    return { failed: "the desk did not answer" };
  }
}

// What a side table keeps from fetchRows: the rows (bare, or under one of the keys), null when the route is missing,
// {failed} when it failed.
function sideTableRows(answer, keys = []) {
  if (answer === null || answer === undefined) return null;
  if (Array.isArray(answer)) return answer;
  if (typeof answer !== "object") return [];
  if (answer.missing) return null;
  if (answer.failed) return { failed: String(answer.failed) };
  for (const key of keys) if (Array.isArray(answer[key])) return answer[key];
  return [];
}

// The status line of a side table whose route is missing or failed; "" when it has rows to show.
function sideTableNote(rows, what) {
  if (rows === null) return `${what} is not on this desk yet; restart the desk after the update.`;
  if (rows && !Array.isArray(rows) && rows.failed) return `${what} could not be read: ${rows.failed}; see the Systems Administrator board.`;
  return "";
}

// The side tables change weekly, not every poll (review, 2026-12-18): the volume clock, the instruments and the
// full-data test status are read when the library page opens and then at most once a minute; the test status every
// five seconds while a run is in progress; all three again after the full-test button (force). The time is stamped
// when a route is asked, so a slow route is not asked again while it is still answering.
const SIDE_TABLES_EVERY = 60000;
const FULL_TEST_RUNNING_EVERY = 5000;
const sideTablesAsked = { all: 0, fullTest: 0 };

// Which side routes a poll at `now` (ms) reads, from when they were last asked and the full-test status in hand.
function sideTablesDue(now, asked, fullTest, force) {
  if (force || now - asked.all >= SIDE_TABLES_EVERY) return { clock: true, instruments: true, fullTest: true };
  const running = Boolean(fullTest && typeof fullTest === "object" && fullTest.running);
  if (running && now - asked.fullTest >= FULL_TEST_RUNNING_EVERY) return { clock: false, instruments: false, fullTest: true };
  return { clock: false, instruments: false, fullTest: false };
}

// The library page: the two strategy tables on every poll, painted as soon as /api/library answers; the side tables
// on their own cadence (sideTablesDue), painted when they arrive.
async function ensureLibrary(force = false) {
  const now = Date.now();
  const due = sideTablesDue(now, sideTablesAsked, state.fullTest, force);
  if (due.clock && due.instruments && due.fullTest) sideTablesAsked.all = now;
  if (due.fullTest) sideTablesAsked.fullTest = now;
  const sides = Promise.all([
    due.clock ? fetchRows("/api/volume-clock") : undefined,
    due.instruments ? fetchRows("/api/instruments") : undefined,
    due.fullTest ? fetchRows("/api/library/full-test") : undefined,
  ]);
  const response = await fetch("/api/library?contract=all");
  const payload = await response.json().catch(() => ({}));
  state.libraryRows = payload.strategies || [];
  state.untestedRows = payload.untested || [];
  state.libraryContracts = payload.contracts || [];
  const select = document.querySelector("#library-contract");
  if (select) {
    const shelves = payload.contracts || [];
    const current = select.value;
    select.innerHTML = shelves.map((item) => `<option value="${escapeHtml(item.contract)}">${escapeHtml(item.label)} (${item.count})</option>`).join("");
    select.value = shelves.some((item) => item.contract === current) ? current : (shelves.some((item) => item.contract === "ES1!") ? "ES1!" : (shelves[0]?.contract || "ES1!"));
  }
  renderLibrary();
  const [clock, instruments, fullTest] = await sides;
  if (due.clock) state.volumeClock = sideTableRows(clock, ["rows"]);
  if (due.instruments) state.instruments = sideTableRows(instruments, ["instruments", "rows"]);
  if (due.fullTest) state.fullTest = fullTest;
  if (due.clock || due.instruments || due.fullTest) {
    renderFullTestStatus();
    renderVolumeClock();
    renderInstruments();
  }
}

function renderLibrary() {
  const body = document.querySelector("#library-table tbody");
  const empty = document.querySelector("#library-empty");
  if (!body) return;
  const contract = document.querySelector("#library-contract")?.value || "ES1!";
  const query = (document.querySelector("#library-search")?.value || "").trim().toLowerCase();
  let rows = state.libraryRows.filter((row) => row.contract === contract);
  if (query) {
    rows = rows.filter((row) => row.title.toLowerCase().includes(query) || String(row.timeframe || "").toLowerCase().includes(query));
  }
  sortLibraryRows(rows, state.librarySort);
  markSorted("#library-table", state.librarySort);
  body.innerHTML = rows.map(libraryRow).join("");
  if (empty) {
    const label = document.querySelector("#library-contract")?.selectedOptions?.[0]?.textContent || "this contract";
    empty.textContent = rows.length ? "" : `No strategy that passed the full data set is filed under ${label}.`;
  }
  renderUntested();
}

function renderUntested() {
  const body = document.querySelector("#untested-table tbody");
  const empty = document.querySelector("#untested-empty");
  if (!body) return;
  const contract = document.querySelector("#library-contract")?.value || "ES1!";
  const query = (document.querySelector("#library-search")?.value || "").trim().toLowerCase();
  let rows = (state.untestedRows || []).filter((row) => row.contract === contract);
  if (query) {
    rows = rows.filter((row) => row.title.toLowerCase().includes(query) || String(row.timeframe || "").toLowerCase().includes(query));
  }
  const counts = document.querySelector("#untested-counts");
  if (counts) {
    counts.textContent = (state.libraryContracts || []).map((item) => `${item.label} ${item.untested || 0}`).join(" · ");
  }
  sortLibraryRows(rows, state.untestedSort);
  markSorted("#untested-table", state.untestedSort);
  body.innerHTML = rows.map(untestedRow).join("");
  if (empty) {
    const label = document.querySelector("#library-contract")?.selectedOptions?.[0]?.textContent || "this contract";
    empty.textContent = rows.length ? "" : `No one-year strategy is waiting for the full-data test under ${label}.`;
  }
  renderFullTestStatus();
  renderVolumeClock();
  renderInstruments();
}

// The charts the full-data test runs (full_data_test.RESEARCH_CHARTS): a 2-minute chart's full data set is too large
// to run there.
const FULL_TEST_CHARTS = new Set(["5m", "15m", "1h"]);

// Splits rows into the ids the full-data test can run and what it would leave out: a hand-added row (kind "Added")
// has no filed values to test, and a row on a chart the test does not run would only come back skipped.
function fullTestSelection(rows) {
  const chosen = { ids: [], added: 0, charts: 0, chartNames: [] };
  for (const row of rows || []) {
    if (!row || row.id == null) continue;
    const chart = String(row.timeframe || "");
    if (row.kind === "Added") {
      chosen.added += 1;
    } else if (!FULL_TEST_CHARTS.has(chart)) {
      chosen.charts += 1;
      if (!chosen.chartNames.includes(chart || "blank")) chosen.chartNames.push(chart || "blank");
    } else {
      chosen.ids.push(String(row.id));
    }
  }
  return chosen;
}

// "1 hand-added row and 2 rows on a 2m chart are left out: the test runs 5m, 15m and 1h rows with filed values."
function fullTestSkippedText(chosen) {
  const parts = [];
  if (chosen.added) parts.push(`${chosen.added} hand-added ${chosen.added === 1 ? "row" : "rows"}`);
  if (chosen.charts) parts.push(`${chosen.charts} ${chosen.charts === 1 ? "row" : "rows"} on a ${chosen.chartNames.join(" or ")} chart`);
  if (!parts.length) return "";
  return `${parts.join(" and ")} ${chosen.added + chosen.charts === 1 ? "is" : "are"} left out: the test runs 5m, 15m and 1h rows with filed values.`;
}

// The Not tested rows on the page right now that the full-data test can run: what "Test on the full data set" sends,
// with the counts of the shown rows it leaves out.
function visibleUntestedIds() {
  const byId = new Map((state.untestedRows || []).map((row) => [String(row.id), row]));
  const shown = Array.from(document.querySelectorAll("#untested-table tbody tr[data-library]")).map((tr) => byId.get(tr.dataset.library) || { id: tr.dataset.library });
  return fullTestSelection(shown);
}

// What a library column sorts by. The size sorts by its micros; the profit and drawdown by the dollars shown.
function librarySortValue(row, key) {
  if (key === "size") return row.trades_on ? row.micros : null;
  if (key === "full_profit") return fullSize(row).profit;
  if (key === "full_drawdown") return fullSize(row).drawdown;
  if (key === "expectancy") return libraryExpectancy(row);
  if (key === "expectancy_r") return libraryExpectancyR(row);
  if (key === "average_win") return tradeAverages(row).win;
  if (key === "average_loss") return tradeAverages(row).loss;
  if (key === "sized_profit") return atSize(row).profit;
  if (key === "sized_drawdown") return atSize(row).drawdown;
  if (key === "recent_30") return row.recent?.["30"]?.net_profit ?? null;
  // The shape sorts passes first (1), then misses (0); a row with no shape measured has no value.
  if (key === "shape") {
    const verdict = shapeVerdict(row);
    return verdict.passes == null ? null : verdict.passes ? 1 : 0;
  }
  if (key === "windows") return windowsText(row);
  if (key === "year_now") return row.year_now?.win_rate ?? null;
  if (key.startsWith("period_")) return row.periods?.[periodNames()[key]]?.win_rate ?? null;
  return row[key];
}

// The library columns that hold words: they sort as words, and their first click reads A to Z.
function libraryTextKey(key) {
  return ["title", "timeframe", "contract_label", "kind", "added_at", "windows"].includes(key);
}

// One column compared the way the table sorts it: words A to Z, numbers with a missing one last either way.
function compareLibraryValues(a, b, text, dir) {
  if (text) {
    const cmp = String(a ?? "").localeCompare(String(b ?? ""));
    return dir === "asc" ? cmp : -cmp;
  }
  const missingA = a == null || !Number.isFinite(Number(a));
  const missingB = b == null || !Number.isFinite(Number(b));
  if (missingA || missingB) return missingA - missingB;
  return dir === "asc" ? Number(a) - Number(b) : Number(b) - Number(a);
}

// Sorts the rows of a library table in place by the clicked column. Rows equal on it follow the owner's rule
// (2026-12-18): the higher win rate first, then more trades, and the time (when the row was added) last.
function sortLibraryRows(rows, { key, dir }) {
  const ties = [["win_rate", "desc"], ["trades", "desc"], ["added_at", "desc"]];
  rows.sort((left, right) => {
    const first = compareLibraryValues(librarySortValue(left, key), librarySortValue(right, key), libraryTextKey(key), dir);
    if (first) return first;
    for (const [tieKey, tieDir] of ties) {
      if (tieKey === key) continue;
      const next = compareLibraryValues(librarySortValue(left, tieKey), librarySortValue(right, tieKey), libraryTextKey(tieKey), tieDir);
      if (next) return next;
    }
    return 0;
  });
}

// "One MES: $1,200.00 profit, $300.00 drawdown. The TradingView Strategy Tester on the ES chart at one
// contract shows ...": what the dollars at the solved size come from, for the hover on a library row.
function libraryRowTip(row) {
  if (!row.trades_on) return "";
  const parts = [];
  // A script that trades N contracts is recorded at N micros, and the tester shows it at N contracts.
  const count = Number(row.unit_contracts) > 1 ? Number(row.unit_contracts) : 1;
  const unit = count > 1 ? `${count} ${row.trades_on}` : `One ${row.trades_on}`;
  if (row.net_profit != null) parts.push(`${unit}: ${money(row.net_profit)} profit${row.max_drawdown == null ? "" : `, ${money(row.max_drawdown)} drawdown`}.`);
  const full = row.full_size || {};
  if (full.net_profit != null) parts.push(`The TradingView Strategy Tester on the ${row.signals_on || row.contract_label || "signal"} chart at ${count > 1 ? `${count} contracts` : "one contract"} shows ${money(full.net_profit)} profit${full.max_drawdown == null ? "" : ` and ${money(full.max_drawdown)} drawdown`}.`);
  return parts.join(" ");
}

// The recent market check (owner, 2026-12-16): the row run again over the last 30 and 90 days with its filed inputs.
function recentCell(row) {
  const recent = row.recent;
  if (!recent) return "";
  const part = (days) => {
    const item = recent[days];
    if (!item || item.net_profit == null) return `${days} days: no result`;
    return `${days} days: ${money(item.net_profit)}, ${item.trades ?? 0} trades${item.win_rate == null ? "" : `, ${item.win_rate}% won`}`;
  };
  const tone = recent.verdict === "Holding up" ? "good" : recent.verdict === "Failing" ? "bad" : "warn";
  return `<span class="recent-${tone}">${escapeHtml(recent.verdict)}</span><small>${escapeHtml(part("30"))}</small><small>${escapeHtml(part("90"))}</small><small>Checked ${escapeHtml(recent.checked_at || "")}</small>`;
}

// The shape caps of objective.py (WINDOWS_MAX, PER_WINDOW_MAX, PER_DAY_MAX), mirrored so the page can name the first
// rule a row's shape misses from the figures the engine measured (row.shape).
function shapeCaps() {
  return { windows: 2, per_window: 3, per_day: 4 };
}

// The shape rule in words, from the caps above, so no sentence the page builds carries its own copy of the numbers.
function shapeRuleText() {
  const caps = shapeCaps();
  return `at most ${caps.windows} windows, ${caps.per_window} entries in a window on one day, ${caps.per_day} a day, never the same kind of trade again in a window after it won`;
}

// The three periods of the full-data test, by column key, under the names full_data_test stores them on the row.
function periodNames() {
  return { period_year_before: "the year before", period_two_years_before: "two years before", period_older_years: "the older years" };
}

// Minutes of the New York day as HH:MM; a window that crosses midnight carries past 1440 and wraps.
function minutesAsClock(minutes) {
  const total = ((Math.round(Number(minutes)) % 1440) + 1440) % 1440;
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
}

// "09:30-17:00, 18:00-09:30": the windows the row's shape holds; "" when none was measured.
function windowsText(row) {
  const windows = row?.shape?.windows;
  if (!Array.isArray(windows) || !windows.length) return "";
  return windows
    .filter((pair) => Array.isArray(pair) && pair.length >= 2 && Number.isFinite(Number(pair[0])) && Number.isFinite(Number(pair[1])))
    .map((pair) => `${minutesAsClock(pair[0])}-${minutesAsClock(pair[1])}`)
    .join(", ");
}

// Passes, or the first shape rule the row misses, from the figures the engine measured. A row without a shape
// (filed before the rule, or hand-added) has no verdict: passes is null and the words say so.
function shapeVerdict(row) {
  const shape = row?.shape;
  if (!shape || typeof shape !== "object") return { passes: null, words: "not measured" };
  const caps = shapeCaps();
  const windows = Array.isArray(shape.windows) ? shape.windows.length : 0;
  if (windows > caps.windows) return { passes: false, words: `${windows} windows, at most ${caps.windows}` };
  // Outside entries count only when the windows were declared (objective.acceptance_misses): a script without window
  // inputs gets the day's two halves, and an entry in the maintenance hour between them is not a miss.
  if (shape.declared && Number(shape.outside_window) > 0) return { passes: false, words: `${Number(shape.outside_window)} ${Number(shape.outside_window) === 1 ? "entry" : "entries"} outside the windows` };
  if (Number(shape.max_per_window) > caps.per_window) return { passes: false, words: `${Number(shape.max_per_window)} entries in one window, at most ${caps.per_window}` };
  if (Number(shape.max_per_day) > caps.per_day) return { passes: false, words: `${Number(shape.max_per_day)} entries in one day, at most ${caps.per_day}` };
  if (Number(shape.retries_after_win) > 0) return { passes: false, words: `${Number(shape.retries_after_win)} ${Number(shape.retries_after_win) === 1 ? "repeat" : "repeats"} of a trade that won` };
  if (Number(row.holes) > 0) return { passes: false, words: `${Number(row.holes)} ${Number(row.holes) === 1 ? "day session" : "day sessions"} missing inside the window` };
  return { passes: true, words: "Passes" };
}

// The Shape cell: the verdict in colour, then the figures under it; blank for a row whose shape was never measured.
function shapeCell(row) {
  const verdict = shapeVerdict(row);
  if (verdict.passes == null) return "";
  const shape = row.shape || {};
  const facts = [];
  if (shape.max_per_day != null) facts.push(`most in a day ${shape.max_per_day}`);
  if (shape.max_per_window != null) facts.push(`in a window ${shape.max_per_window}`);
  if (shape.days != null) facts.push(`${shape.days} trading days`);
  if (shape.declared === false) facts.push("windows not declared: the day's two halves");
  return `<span class="recent-${verdict.passes ? "good" : "bad"}">${escapeHtml(verdict.passes ? "Passes" : verdict.words)}</span>${facts.length ? `<small>${escapeHtml(facts.join(" · "))}</small>` : ""}`;
}

// The Year now cell (owner, 2026-12-18): the weekly re-measure on the newest year with the filed values.
function yearNowCell(row) {
  const now = row.year_now;
  if (!now || typeof now !== "object") return "";
  const parts = [];
  if (now.win_rate != null) parts.push(`${now.win_rate}%`);
  if (now.net_profit != null) parts.push(money(now.net_profit));
  const tone = now.passed === true ? "good" : now.passed === false ? "bad" : "warn";
  const verdict = now.passed === true ? "Meets the boxes" : now.passed === false ? "Under the bar" : "Measured";
  const misses = Array.isArray(now.misses) ? now.misses : now.misses && typeof now.misses === "object" ? Object.keys(now.misses) : [];
  return `<span class="recent-${tone}">${escapeHtml(verdict)}</span><small>${escapeHtml(parts.join(" · ") || "no result")}${now.trades != null ? ` · ${now.trades} trades` : ""}</small>${misses.length ? `<small>${escapeHtml(`misses ${misses.map((miss) => String(miss).replace(/_/g, " ")).join(", ")}`)}</small>` : ""}${now.checked_at ? `<small>Checked ${escapeHtml(now.checked_at)}</small>` : ""}`;
}

// One period of the full-data test: win rate and net profit, blank until the test is run on the row.
function periodCell(row, name) {
  const period = row.periods?.[name];
  if (!period || typeof period !== "object") return "";
  const parts = [];
  if (period.win_rate != null) parts.push(`${period.win_rate}%`);
  if (period.net_profit != null) parts.push(money(period.net_profit));
  const tone = period.passed === true ? "good" : period.passed === false ? "bad" : "warn";
  const dates = period.from || period.to ? `<small>${escapeHtml(`${period.from || ""} to ${period.to || ""}`.trim())}</small>` : "";
  return `<span class="recent-${tone}">${escapeHtml(parts.join(" · ") || (period.error ? "Did not run" : "no result"))}</span><small>${period.trades != null ? `${period.trades} trades · ` : ""}${period.passed === true ? "passes" : period.passed === false ? "misses" : "not judged"}</small>${dates}`;
}

// A row of the library table. The Not tested table adds the three full-data periods (untestedRow).
function libraryRow(row) {
  return libraryCells(row, false);
}

function untestedRow(row) {
  return libraryCells(row, true);
}

function libraryCells(row, withPeriods) {
  const shown = atSize(row);
  const full = fullSize(row);
  const tip = escapeHtml(libraryRowTip(row));
  const measured = row.net_profit != null;
  // What to trade: the micros, with the chart the signals come from. A row on its own contract says so.
  const trade = shown.micro
    ? `${escapeHtml(shown.size)}<small>signals on the ${escapeHtml(row.signals_on || row.contract_label || "")} chart</small>`
    : (measured ? "<small>its own contract</small>" : "");
  const repriced = row.repriced ? `<small title="Measured in full-size dollars before the trades were counted on the micro. The dollars are a tenth of each move at the micro commission; the profit factor, win rate and weeks are as first measured.">Re-priced from the full-size result</small>` : "";
  const periods = withPeriods ? Object.values(periodNames()).map((name) => `\n    <td>${periodCell(row, name)}</td>`).join("") : "";
  return `<tr data-library="${escapeHtml(row.id)}" data-contract="${escapeHtml(row.contract)}">
    <td>${escapeHtml(row.title)}</td>
    <td>${escapeHtml(row.fails ? `Fails: ${row.fails}` : (row.kind || (row.target_met ? "Target met" : "Under the target")))}${repriced}</td>
    <td>${escapeHtml(row.contract_label)}</td>
    <td>${escapeHtml(row.timeframe || "")}</td>
    <td title="${tip}">${full.profit == null ? "" : money(full.profit)}</td>
    <td title="${tip}">${full.drawdown == null ? "" : money(full.drawdown)}</td>
    <td>${row.trades ?? ""}</td>
    <td>${row.win_rate == null ? "" : `${row.win_rate}%`}</td>
    <td>${escapeHtml(row.profit_factor)}</td>
    <td>${tradeAverages(row).win == null ? "" : money(tradeAverages(row).win)}</td>
    <td>${tradeAverages(row).loss == null ? "" : money(tradeAverages(row).loss)}</td>
    <td>${libraryExpectancy(row) == null ? "" : money(libraryExpectancy(row))}</td>
    <td title="${libraryRisk(row) == null ? "No dollar stop is recorded" : `1R is ${escapeHtml(money(libraryRisk(row)))}: the stop times the contracts`}">${rMultiple(libraryExpectancyR(row))}</td>
    <td>${row.biggest_winner == null ? "" : money(row.biggest_winner)}</td>
    <td>${row.biggest_loser == null ? "" : money(row.biggest_loser)}</td>
    <td>${escapeHtml(row.months)}</td>
    <td>${recentCell(row)}</td>
    <td>${shapeCell(row)}</td>
    <td>${escapeHtml(windowsText(row))}</td>
    <td>${yearNowCell(row)}</td>${periods}
    <td>${escapeHtml(row.added_at || "")}</td>
    <td><button type="button" class="row-delete" data-delete="${escapeHtml(row.id)}" data-contract="${escapeHtml(row.contract)}">Delete</button></td>
  </tr>`;
}

const ACTIVE_CONTRACTS = ["ES1!", "NQ1!", "GC1!", "MNQ1!"];
const ACTIVE_FRAMES = ["1m", "2m", "5m", "15m"];
const activeDrafts = new Map();

function cardScript(row) {
  const saved = row?.text || "";
  const drafted = activeDrafts.get(row?.id) || "";
  if (/strategy\s*\(/.test(drafted) && drafted !== saved) return drafted;
  return saved;
}

function armStart(card) {
  const button = card.querySelector("[data-start]");
  if (!button) return;
  const text = card.querySelector("textarea")?.value || "";
  const full = (state.book.executing || []).length >= 2;
  button.disabled = full || !/strategy\s*\(/.test(text);
}

function paintCardHeading(card) {
  const heading = card.querySelector("h3");
  if (!heading) return;
  const text = card.querySelector("textarea")?.value || "";
  const title = (text.match(/strategy\s*\(\s*(?:title\s*=\s*)?"([^"]+)"/) || [])[1];
  if (!title) return;
  const contract = card.querySelector("[data-contract]")?.value || "";
  const frame = card.querySelector("[data-frame]")?.value || "";
  heading.textContent = `${title} · ${contract} ${frame}`;
}

function renderActive() {
  const list = document.querySelector("#active-list");
  if (!list || state.channel !== "active") return;
  paintTrader();
  if (!traderFresh()) loadTrader();
  const rows = state.book.active_strategies || [];
  const executing = state.book.executing || [];
  const running = new Map(executing.map((slot) => [slot.id, slot]));
  const traded = state.book.account_trader?.on ? state.book.account_trader.strategy_id : "";
  const stamp = rows.map((row) => `${row.id}:${row.id === traded}:${row.locked}:${row.instrument}:${row.timeframe}:${row.title}:${cardScript(row).length}:${running.get(row.id)?.trader || ""}:${running.get(row.id)?.feed || ""}`).join("|") + `|${executing.length}`;
  const editing = list.contains(document.activeElement) && document.activeElement.matches("textarea, input");
  if (list.dataset.stamp !== stamp && editing) {
    // Painting the list again would take the box away from the person typing in it.
    list.dataset.held = "1";
  } else if (list.dataset.stamp !== stamp) {
    list.dataset.stamp = stamp;
    const full = executing.length >= 2;
    list.innerHTML = rows.map((row) => {
      const slot = running.get(row.id);
      const fixed = row.locked || slot ? "disabled" : "";
      const contract = row.instrument || "ES1!";
      const frame = row.timeframe || "5m";
      const text = cardScript(row);
      const startable = !slot && !full && /strategy\s*\(/.test(text);
      return `
    <article class="active-card ${slot ? "executing" : ""}" data-id="${escapeHtml(row.id)}">
      <h3>${escapeHtml(row.title || "Strategy")} · ${escapeHtml(contract)} ${escapeHtml(frame)}</h3>
      <div class="row">
        <label>Chart
          <select data-contract ${fixed}>
            ${ACTIVE_CONTRACTS.map((item) => `<option ${item === contract ? "selected" : ""}>${item}</option>`).join("")}
          </select>
        </label>
        <label>Timeframe
          <select data-frame ${fixed}>
            ${ACTIVE_FRAMES.map((item) => `<option ${item === frame ? "selected" : ""}>${item}</option>`).join("")}
          </select>
        </label>
        <button type="button" data-submit ${row.locked || slot ? "disabled" : ""}>Submit</button>
        ${slot
          ? `<button type="button" data-stop ${row.id === traded ? `disabled title="It is trading your account. Turn that off first."` : ""}>Stop ${escapeHtml(slot.trader.toLowerCase())}</button>`
          : `<button type="button" data-start ${startable ? "" : "disabled"} title="${full ? "Two strategies are executing. Stop one first." : ""}">Start ${escapeHtml(nextTrader(executing).toLowerCase())}</button>`}
        <button type="button" data-remove ${slot ? "disabled" : ""}>Remove</button>
      </div>
      <p class="exec-status"></p>
      <textarea ${row.locked || slot ? "readonly" : ""}>${escapeHtml(text)}</textarea>
    </article>`;
    }).join("") || "<p>No active strategy. Add one for the floor trader to execute.</p>";
  }
  list.querySelectorAll(".active-card").forEach((card) => {
    const line = card.querySelector(".exec-status");
    if (line) line.innerHTML = executionLine(running.get(card.dataset.id));
  });
}

function nextTrader(executing) {
  return executing.some((slot) => slot.trader === "Floor Trader") ? "Quantitative Trader" : "Floor Trader";
}

function executionLine(slot) {
  if (!slot) return "Not executing.";
  const held = slot.position;
  const where = held ? (held.mode === "live" ? `on ${escapeHtml(held.account)}` : "on paper") : "";
  const trade = held
    ? `<strong>${held.side === "long" ? "Long" : "Short"} ${held.qty} ${escapeHtml(held.contract || slot.contract)} from ${held.entry}</strong> ${where} since ${escapeHtml(held.entry_time || "")} ET. ${held.last == null ? "No price now." : `Last ${held.last}, open P&L ${money(held.pnl ?? 0)}.`}`
      + `${held.stop != null ? ` Stop ${held.stop}.` : ""}${held.take_profit != null ? ` Target ${held.take_profit}.` : ""}`
    : "<strong>Flat</strong>, waiting for the script's next entry.";
  const record = `${slot.trades} closed trade${slot.trades === 1 ? "" : "s"}, ${slot.wins} won, realized ${money(slot.realized)}.`;
  const bar = slot.last_bar ? ` Newest ${escapeHtml(slot.timeframe)} bar ${escapeHtml(slot.last_bar)} ET.` : "";
  const feed = slot.feed === "ninjatrader"
    ? " Candles come from NinjaTrader. Fills stay on paper so they can be compared with the floor trader."
    : " Candles come from TradingView alerts.";
  const engine = slot.engine?.running
    ? `<br />The ${escapeHtml(slot.trader.toLowerCase())}'s trading engine is process ${slot.engine.pid}. It ran the script ${slot.engine.runs} time${slot.engine.runs === 1 ? "" : "s"}${slot.engine.last_run ? `, last at ${escapeHtml(slot.engine.last_run)} in ${slot.engine.seconds}s` : ""}.`
    : "<br />The trading engine starts on the first check.";
  return `${escapeHtml(slot.trader)} is executing since ${escapeHtml(slot.started)} ET. ${trade} ${record}${bar}${feed}`
    + `${engine}${slot.note ? `<br />${escapeHtml(slot.note)}` : ""}`;
}

async function postExecution(path, body) {
  const note = document.querySelector("#active-note");
  if (note) note.textContent = "Asking the desk…";
  let response;
  try {
    response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Desk-Page": "1" },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch (error) {
    if (note) note.textContent = "The desk did not answer.";
    return null;
  }
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (note) note.textContent = payload.detail || "The desk refused.";
    return null;
  }
  if (note) note.textContent = payload.note || "";
  const list = document.querySelector("#active-list");
  if (list) delete list.dataset.stamp;
  state.paint = "";
  refresh();
  return payload;
}

let activeEpoch = 0;

function showActive(rows) {
  activeEpoch += 1;
  state.book.active_strategies = rows;
  const list = document.querySelector("#active-list");
  if (list) delete list.dataset.stamp;
  renderActive();
}

async function activeRequest(path, body, failed) {
  const epoch = activeEpoch;
  const note = document.querySelector("#active-note");
  let response;
  try {
    response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Desk-Page": "1" },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch (error) {
    if (note) note.textContent = failed;
    return null;
  }
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (note) note.textContent = payload.detail || failed;
    return null;
  }
  if (epoch === activeEpoch && Array.isArray(payload.strategies)) {
    const painted = (state.book.active_strategies || []).map((row) => `${row.id}:${row.title}`).join(",");
    state.book.active_strategies = payload.strategies;
    const saved = payload.strategies.map((row) => `${row.id}:${row.title}`).join(",");
    if (saved !== painted) {
      const list = document.querySelector("#active-list");
      if (list) delete list.dataset.stamp;
      renderActive();
    }
  }
  state.paint = "";
  refresh();
  return payload;
}

async function saveCard(row) {
  const payload = await activeRequest(`/api/active-strategies/${encodeURIComponent(row.id)}`, row, "The strategy was not saved.");
  const note = document.querySelector("#active-note");
  if (payload && note) note.textContent = `Saved ${row.title || "the card"} on the desk.`;
  return payload;
}

const activeSaveTimers = new Map();

function queueCardSave(card, wait = 500) {
  const id = card.dataset.id;
  clearTimeout(activeSaveTimers.get(id));
  activeSaveTimers.set(id, setTimeout(() => {
    activeSaveTimers.delete(id);
    const painted = document.querySelector(`#active-list .active-card[data-id="${CSS.escape(id)}"]`);
    if (painted) saveCard(cardFromDom(painted));
  }, wait));
}

async function flushCardSave(card) {
  clearTimeout(activeSaveTimers.get(card.dataset.id));
  activeSaveTimers.delete(card.dataset.id);
  return saveCard(cardFromDom(card));
}

function cardFromDom(card) {
  const typed = card.querySelector("textarea").value;
  const draft = activeDrafts.get(card.dataset.id) || "";
  const text = /strategy\s*\(/.test(typed) || !/strategy\s*\(/.test(draft) ? typed : draft;
  return {
    id: card.dataset.id,
    account: "paper",
    text,
    title: (text.match(/strategy\s*\(\s*(?:title\s*=\s*)?"([^"]+)"/) || [])[1] || "Strategy",
    instrument: card.querySelector("[data-contract]").value,
    timeframe: card.querySelector("[data-frame]").value,
    order_instrument: "",
    locked: Boolean((state.book.active_strategies || []).find((row) => row.id === card.dataset.id)?.locked),
  };
}

async function loadResearchGuide() {
  const guide = document.querySelector("#research-guide");
  if (!guide || guide.dataset.dirty === "1") return;
  const now = Date.now();
  if (guide.dataset.at && now - Number(guide.dataset.at) < 20000) return;
  guide.dataset.at = String(now);
  try {
    const response = await fetch("/api/research-guide");
    const payload = await response.json();
    if (guide.dataset.dirty === "1") return;
    guide.value = payload.text || "";
  } catch (error) {
    guide.dataset.at = "";
    const note = document.querySelector("#research-guide-note");
    if (note) note.textContent = "The research guide could not be loaded.";
  }
}

async function saveResearchGuide() {
  const guide = document.querySelector("#research-guide");
  const note = document.querySelector("#research-guide-note");
  const button = document.querySelector("#research-guide-save");
  if (!guide || !guide.dataset.at) return;
  if (button) button.disabled = true;
  if (note) note.textContent = "Saving.";
  try {
    const response = await fetch("/api/research-guide", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: guide.value }),
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      if (note) note.textContent = payload.detail || "Not saved.";
      return;
    }
    guide.value = payload.text || guide.value;
    guide.dataset.dirty = "";
    guide.dataset.at = String(Date.now());
    if (note) note.textContent = "Saved. The researchers read this on the next decision.";
  } catch (error) {
    if (note) note.textContent = "Not saved.";
  } finally {
    if (button) button.disabled = false;
  }
}

document.querySelector("#research-guide")?.addEventListener("input", (event) => {
  event.target.dataset.dirty = "1";
  const note = document.querySelector("#research-guide-note");
  if (note) note.textContent = "";
});
document.querySelector("#research-guide-save")?.addEventListener("click", saveResearchGuide);

let checksFetched = 0;

async function loadChecks() {
  const body = document.querySelector("#tv-checks tbody");
  if (!body || state.channel !== "engine" || Date.now() - checksFetched < 15000) return;
  checksFetched = Date.now();
  let payload = {};
  try {
    payload = await (await fetch("/api/tradingview-checks")).json();
  } catch (error) {
    return;
  }
  const note = document.querySelector("#tv-checks-note");
  if (note && payload.running && !(payload.reports || []).length) note.textContent = "The engine is running each TradingView trade list again.";
  const figures = (m) => m ? `${money(m.net_profit)} · drawdown ${money(m.max_drawdown)} · ${m.trades} trades · ${m.win_rate ?? "–"}% won · factor ${m.profit_factor ?? "–"}` : "";
  body.innerHTML = (payload.reports || []).map((r) => {
    if (r.error) return `<tr><td>${escapeHtml(r.title || r.file || "")}</td><td colspan="5">${escapeHtml(r.error)}</td></tr>`;
    const same = r.identical_from;
    const identical = `${r.matched} of ${r.expected}` + (same ? `. Every trade from ${escapeHtml(same.from)} on (${same.trades}) is identical.` : "");
    const missing = (r.longest_missing || r.missing_bars || []).join("; ") || "None";
    const borrowed = (r.filled_from_yahoo || []).join("; ");
    const where = borrowed ? `${missing}. Filled from Yahoo: ${borrowed}` : missing;
    return `<tr>
      <td>${escapeHtml(r.title)}</td>
      <td>${escapeHtml(r.timeframe)} ${escapeHtml(r.instrument)} from ${escapeHtml((r.range || [""])[0])}</td>
      <td>${identical}</td>
      <td>${figures(r.tradingview)}</td>
      <td>${figures(r.engine)}</td>
      <td>${escapeHtml(where)}</td>
    </tr>`;
  }).join("") || `<tr><td colspan="6">${payload.running ? "Running the checks." : "No Strategy Tester trade list is saved in the project root."}</td></tr>`;
}

function renderGaps(report) {
  const el = document.querySelector("#rnd-gaps");
  if (!el) return;
  const row = report || {};
  const asked = Boolean(row.at);
  if (!asked) {
    el.innerHTML = "<h3>Portfolio Manager</h3><p>Ask for the backtest report. The table lists the three acceptance misses and the measured result beside the bar.</p>";
    return;
  }
  if (!row.ready || !(row.rows || []).length) {
    el.innerHTML = "<h3>Portfolio Manager</h3><p>The Portfolio Manager is reading the finished backtests.</p>";
    return;
  }
  const passed = Number(row.passed) || 0;
  const counted = Number(row.trials) || 0;
  const head = `${passed.toLocaleString("en-US")} of ${counted.toLocaleString("en-US")} backtests clear every acceptance box that is on.`;
  const body = (row.rows || []).map((item) => `<tr>
    <td>${escapeHtml(item.reason)}</td>
    <td>${escapeHtml(item.typical)}</td>
    <td>${escapeHtml(item.acceptance)}</td>
    <td>${escapeHtml(item.compared)}</td>
    <td>${escapeHtml(item.misses)}</td>
    <td>${gapScripts(item)}</td>
  </tr>`).join("");
  el.innerHTML = `<h3>Portfolio Manager</h3><p>${escapeHtml(head)} Asked ${escapeHtml(row.at)}.</p>
    <table>
      <thead><tr><th>Miss</th><th>Typical result</th><th>Acceptance</th><th>Compared with the bar</th><th>Backtests</th><th>Scripts behind it</th></tr></thead>
      <tbody>${body}</tbody>
    </table>`;
}

// The scripts whose backtests make up one miss, most misses first, each with its own typical result.
function gapScripts(item) {
  const scripts = Array.isArray(item.scripts) ? item.scripts : [];
  if (!scripts.length) return "Ask again to name the scripts.";
  const list = scripts.map((script) => `<li>${escapeHtml(script.title)}: ${Number(script.misses).toLocaleString("en-US")} of ${Number(script.tried).toLocaleString("en-US")}, typical ${escapeHtml(script.typical)}</li>`).join("");
  const more = (Number(item.script_count) || scripts.length) - scripts.length;
  return `<ul class="gap-scripts">${list}</ul>${more > 0 ? `<span class="hint">and ${more.toLocaleString("en-US")} more script${more === 1 ? "" : "s"}</span>` : ""}`;
}

async function askBacktestReport() {
  const button = document.querySelector("#rnd-report");
  const el = document.querySelector("#rnd-gaps");
  if (button) button.disabled = true;
  if (el) el.innerHTML = "<h3>Portfolio Manager</h3><p>The Portfolio Manager is reading the finished backtests.</p>";
  try {
    const response = await fetch("/api/rnd/acceptance-report", { method: "POST" });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      if (el) el.innerHTML = `<h3>Portfolio Manager</h3><p>${escapeHtml(payload.detail || "The Portfolio Manager could not answer.")}</p>`;
      return;
    }
    if (!state.lab) state.lab = {};
    state.lab.acceptance_report = payload;
    renderGaps(payload);
  } catch (error) {
    if (el) el.innerHTML = "<h3>Portfolio Manager</h3><p>The Portfolio Manager could not answer.</p>";
  } finally {
    if (button) button.disabled = false;
  }
}

function renderLab() {
  loadResearchGuide();
  loadChecks();
  renderUnderTheHood();
  const lab = state.lab || {};
  const status = document.querySelector("#engine-status");
  if (status) {
    const count = (lab.trials || []).length;
    status.textContent = lab.running
      ? "The chart developers are running the engines."
      : count
        ? `The chart developers ran ${count} test${count === 1 ? "" : "s"}.`
        : "The chart developers have not run a test yet.";
  }
  const accepted = lab.accepted || [];
  const acceptedEl = document.querySelector("#engine-accepted");
  if (acceptedEl) {
    acceptedEl.innerHTML = accepted.map((item) => {
      // A result counted on a micro is shown at its solved size, with the size named.
      const figures = (row, comma) => {
        const at = atSize(row);
        return `profit ${at.profit ?? ""}${comma} drawdown ${at.drawdown ?? ""}${at.size ? ` at ${at.size}` : ""}`;
      };
      const frames = (item.frames || []).map((frame) => `${frame.timeframe} ${figures(frame, "")}`).join("; ");
      return `<p>${item.title}: ${figures(item.backtest, ",")}, trades ${(item.backtest || {}).trades ?? ""}. Eligible for the vote. You turn the winner live.</p>${frames ? `<p>${frames}</p>` : ""}`;
    }).join("") || "<p>Nothing has cleared the trailing floor yet.</p>";
  }
  const playbook = lab.playbook || [];
  const playbookEl = document.querySelector("#engine-playbook");
  if (playbookEl) {
    playbookEl.innerHTML = playbook.map((item) => {
      const shown = atSize(item.backtest);
      return `<p>${item.title}: profit ${shown.profit ?? ""}, drawdown ${shown.drawdown ?? ""}${shown.size ? ` at ${shown.size}` : ""}. ${item.why || ""}</p>`;
    }).join("") || "<p>No rule has reached the profit target inside the trailing floor yet.</p>";
  }
  const scrapped = lab.scrapped || [];
  const scrappedEl = document.querySelector("#engine-scrapped");
  if (scrappedEl) {
    scrappedEl.innerHTML = scrapped.map((item) => `<p>${item.name}: best ${item.best} at ${item.net_profit} after ${item.changes} changes.</p>`).join("") || "<p>Nothing scrapped yet.</p>";
  }
  renderGaps(lab.acceptance_report);
  const boardEl = document.querySelector("#rnd-board");
  if (boardEl) {
    const slate = lab.slate || [];
    const studying = Boolean(lab.studying);
    const current = studying ? slate[0] : null;
    const upcoming = studying ? slate.slice(1, 3) : slate.slice(0, 2);
    const now = current
      ? `<h3>Now</h3><p>${escapeHtml(current.title)}</p>`
      : `<h3>Now</h3><p>No strategy is being studied.</p>`;
    const next = upcoming.length
      ? `<h3>Up next</h3>${upcoming.map((item) => `<p>${escapeHtml(item.title)}</p>`).join("")}`
      : `<h3>Up next</h3><p>No strategies are waiting.</p>`;
    boardEl.innerHTML = now + next;
  }
}

async function runLab() {
  const response = await fetch("/api/lab/run", { method: "POST" });
  const payload = await response.json().catch(() => ({}));
  const status = document.querySelector("#engine-status");
  if (!response.ok && status) status.textContent = payload.detail || "The engine did not start.";
  state.paint = "";
  refresh();
}

channelsEl.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-channel]");
  if (!button) return;
  state.channel = button.dataset.channel;
  state.paint = "";
  renderChannels();
  renderFeed();
});

let agentTipButton = null;
channelsEl.addEventListener("mouseover", (event) => {
  const button = event.target.closest("button[data-duties]");
  if (!button || button === agentTipButton) return;
  agentTipButton = button;
  showAgentTip(button);
});
channelsEl.addEventListener("mouseout", (event) => {
  const button = event.target.closest("button[data-duties]");
  if (!button || button.contains(event.relatedTarget)) return;
  if (agentTipButton === button) agentTipButton = null;
  hideAgentTip();
});
channelsEl.addEventListener("focusin", (event) => {
  const button = event.target.closest("button[data-duties]");
  if (!button) return;
  agentTipButton = button;
  showAgentTip(button);
});
channelsEl.addEventListener("focusout", (event) => {
  const button = event.target.closest("button[data-duties]");
  if (!button) return;
  agentTipButton = null;
  hideAgentTip();
});
document.querySelector(".rail")?.addEventListener("scroll", () => {
  agentTipButton = null;
  hideAgentTip();
}, { passive: true });

document.querySelector("#strategy-list").addEventListener("change", async (event) => {
  const id = event.target.dataset.toggle;
  if (!id) return;
  const response = await fetch(`/api/strategies/${encodeURIComponent(id)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ active: event.target.checked }),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    document.querySelector("#strategy-card").textContent = payload.detail || "That strategy could not be changed.";
    return;
  }
  state.paint = "";
  refresh();
});

document.querySelector("#strategy-list").addEventListener("click", async (event) => {
  const id = event.target.dataset.pine;
  if (!id) return;
  const response = await fetch(`/api/strategies/${encodeURIComponent(id)}`);
  const payload = await response.json().catch(() => ({}));
  document.querySelector("#pine-view").textContent = response.ok ? payload.pine || "" : (payload.detail || "Pine script is not available.");
});

let stopSent = false;
stopBtn.addEventListener("click", async () => {
  if (stopSent) return;
  stopSent = true;
  stopBtn.disabled = true;
  nowText.textContent = "Stopping the researchers.";
  pillEl.textContent = "Stopping";
  try {
    const response = await fetch("/api/runs/stop", { method: "POST" });
    if (!response.ok) throw new Error("stop failed");
  } catch (error) {
    stopSent = false;
    stopBtn.disabled = false;
    nowText.textContent = "Stop did not reach the desk. Try the button again.";
    return;
  }
  state.paint = "";
  refresh();
});

startBtn.addEventListener("click", async () => {
  startBtn.disabled = true;
  nowText.textContent = "Starting the researchers.";
  pillEl.textContent = "Starting";
  try {
    const response = await fetch("/api/runs/start", { method: "POST" });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok || payload.started === false) throw new Error("start failed");
  } catch (error) {
    startBtn.disabled = false;
    nowText.textContent = "Start did not reach the desk. Try the button again.";
    return;
  }
  state.paint = "";
  refresh();
});

holdBtn.addEventListener("click", async () => {
  if (holdBtn.disabled) return;
  holdBtn.disabled = true;
  const holding = Boolean(state.snapshot && state.snapshot.hold_new);
  const path = holding ? "/api/runs/release-new" : "/api/runs/hold-new";
  try {
    const response = await fetch(path, { method: "POST" });
    if (!response.ok) throw new Error("hold failed");
  } catch (error) {
    holdBtn.disabled = false;
    nowText.textContent = "That control did not reach the desk. Try the button again.";
    return;
  }
  state.paint = "";
  refresh();
});

document.querySelector("#untested-table").addEventListener("click", (event) => {
  const sort = event.target.closest("th[data-sort]");
  if (sort) {
    const key = sort.dataset.sort;
    if (state.untestedSort.key === key) state.untestedSort.dir = state.untestedSort.dir === "asc" ? "desc" : "asc";
    else state.untestedSort = { key, dir: libraryTextKey(key) ? "asc" : "desc" };
    renderUntested();
    return;
  }
  const remove = event.target.closest("[data-delete]");
  if (remove) {
    deleteLibrary(remove.dataset.delete, remove.dataset.contract);
    return;
  }
  const row = event.target.closest("tr[data-library]");
  if (row) openStrategy(row.dataset.library, "library", row.dataset.contract);
});
document.querySelector("#untested-add").addEventListener("click", openLibraryAdd);

document.querySelector("#library-table").addEventListener("click", (event) => {
  const sort = event.target.closest("th[data-sort]");
  if (sort) {
    const key = sort.dataset.sort;
    if (state.librarySort.key === key) state.librarySort.dir = state.librarySort.dir === "asc" ? "desc" : "asc";
    else state.librarySort = { key, dir: libraryTextKey(key) ? "asc" : "desc" };
    renderLibrary();
    return;
  }
  const remove = event.target.closest("[data-delete]");
  if (remove) {
    deleteLibrary(remove.dataset.delete, remove.dataset.contract);
    return;
  }
  const row = event.target.closest("tr[data-library]");
  if (row) openStrategy(row.dataset.library, "library", row.dataset.contract);
});
document.querySelector("#library-contract").addEventListener("change", renderLibrary);
document.querySelector("#library-search").addEventListener("input", renderLibrary);

// "Test on the full data set" (owner, 2026-12-18): the Not tested rows on the page are run on the older bars research
// never saw. The desk answers at once; the per-period cells fill in as the page re-reads the library while it runs.
// What the last click left out, kept beside the desk's status line until the next click.
let fullTestSkippedNote = "";
document.querySelector("#untested-full-test")?.addEventListener("click", async (event) => {
  const button = event.currentTarget;
  const status = document.querySelector("#untested-full-status");
  const chosen = visibleUntestedIds();
  const ids = chosen.ids;
  fullTestSkippedNote = fullTestSkippedText(chosen);
  if (!ids.length) {
    if (status) status.textContent = fullTestSkippedNote ? `No row shown can be tested. ${fullTestSkippedNote}` : "No row is shown to test. Pick a contract that has rows on the Not tested list.";
    return;
  }
  button.disabled = true;
  try {
    const response = await fetch("/api/library/full-test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids }),
    });
    const body = await response.json().catch(() => ({}));
    if (status) {
      if (response.status === 404) status.textContent = "The full-data test is not on this desk yet; restart the desk after the update.";
      else if (!response.ok) status.textContent = typeof body.detail === "string" && body.detail ? body.detail : "The full-data test did not start.";
      else if (body.started === false) status.textContent = body.detail || "The full-data test is already running.";
      else status.textContent = `Testing ${ids.length} ${ids.length === 1 ? "row" : "rows"} on the full data set; the periods fill in row by row and the board reports when it is done.${fullTestSkippedNote ? ` ${fullTestSkippedNote}` : ""}`;
    }
  } catch (error) {
    if (status) status.textContent = "The full-data test did not reach the desk. Try the button again.";
  } finally {
    button.disabled = false;
  }
  ensureLibrary(true);
});

// One line about the full-data test from GET /api/library/full-test ({running, started_at, finished_at, total, done,
// current, results: [{id, verdict, filed, periods, reason}], error}): running or not, how far, and the last results.
function fullTestStatusText(test) {
  if (test === null || test === undefined || test.missing) return "The full-data test is not on this desk yet.";
  if (typeof test !== "object") return "";
  if (test.failed) return `The full-data test status could not be read: ${test.failed}; see the Systems Administrator board.`;
  const results = Array.isArray(test.results) ? test.results : [];
  const count = (word) => results.filter((item) => String(item?.verdict || "").startsWith(word)).length;
  const total = Number(test.total);
  const done = Number(test.done);
  const parts = [];
  if (test.running) {
    parts.push(Number.isFinite(total) && total > 0 && Number.isFinite(done) ? `Testing on the full data set: ${done} of ${total} rows done.` : "Testing on the full data set.");
    if (test.current) parts.push(`Now: ${test.current}.`);
  } else if (test.finished_at || test.started_at) {
    parts.push(`Last full-data test ${test.finished_at ? `finished ${test.finished_at}` : `started ${test.started_at}`}${results.length ? ` on ${results.length} ${results.length === 1 ? "row" : "rows"}` : ""}.`);
    if (results.length) parts.push(`${count("Passed")} passed every period and moved to the library, ${count("Failed")} failed a period, ${count("Skipped") + count("Not run")} skipped or not run.`);
  } else {
    parts.push("The full-data test has not been run yet.");
  }
  if (test.error) parts.push(`Error: ${test.error}`);
  if (typeof test.detail === "string" && test.detail) parts.push(test.detail);
  return parts.join(" ");
}

function renderFullTestStatus() {
  const status = document.querySelector("#untested-full-status");
  const button = document.querySelector("#untested-full-test");
  if (!status) return;
  const test = state.fullTest;
  // A message the button just wrote stays until the desk's own status says something.
  if (test && typeof test === "object" && (test.running || test.finished_at || test.started_at || test.error || test.failed)) {
    status.textContent = `${fullTestStatusText(test)}${fullTestSkippedNote ? ` ${fullTestSkippedNote}` : ""}`;
  } else if (!status.textContent) {
    status.textContent = fullTestStatusText(test);
  }
  if (button) button.disabled = Boolean(test && typeof test === "object" && test.running);
}

// When each instrument is busy (owner, 2026-12-18): the volume clock's rows, sortable by every heading.
const volumeClockState = { sort: { key: "busiest_hour_share", dir: "desc" } };
const VOLUME_CLOCK_LOW_FIRST = new Set(["root"]);

function volumeClockValue(row, key) {
  return row[key] ?? null;
}

function clockShare(hours, share) {
  if (!hours) return "";
  return `${escapeHtml(hours)}${share == null ? "" : `<small>${escapeHtml(String(share))}% of the day</small>`}`;
}

function volumeClockRow(row) {
  const measured = row.measured_at ? new Date(Number(row.measured_at) * 1000) : null;
  const when = measured && !Number.isNaN(measured.getTime()) ? measured.toLocaleString("en-US", { timeZone: "America/New_York", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "";
  return `<tr>
    <td>${escapeHtml(row.root || "")}${row.error ? `<small>${escapeHtml(String(row.error))}</small>` : ""}</td>
    <td>${clockShare(row.busiest_hour, row.busiest_hour_share)}</td>
    <td>${clockShare(row.second_hour, row.second_hour_share)}</td>
    <td>${clockShare(row.third_hour, row.third_hour_share)}</td>
    <td>${clockShare(row.busiest_half_hour, row.busiest_half_hour_share)}</td>
    <td>${row.evening_share == null ? "" : `${escapeHtml(String(row.evening_share))}%`}</td>
    <td>${row.day_share == null ? "" : `${escapeHtml(String(row.day_share))}%`}</td>
    <td>${row.sessions ?? ""}</td>
    <td>${escapeHtml(when)}</td>
  </tr>`;
}

function renderVolumeClock() {
  const body = document.querySelector("#volume-clock-table tbody");
  const status = document.querySelector("#volume-clock-status");
  if (!body) return;
  const rows = state.volumeClock;
  const note = sideTableNote(rows, "The volume clock");
  if (note) {
    body.innerHTML = "";
    if (status) status.textContent = note;
    return;
  }
  const shown = (rows || []).slice();
  sortBy(shown, volumeClockState.sort, volumeClockValue);
  markSorted("#volume-clock-table", volumeClockState.sort);
  body.innerHTML = shown.map(volumeClockRow).join("");
  if (status) {
    status.textContent = shown.length
      ? `${shown.length} instruments measured over the newest year of 5-minute bars. The search keeps a window's start inside the busiest hours and the evening open.`
      : "The volume clock has not been measured yet. It measures ten minutes after the desk starts, then once a week; Measure again now runs it at once.";
  }
}

document.querySelector("#volume-clock-table thead")?.addEventListener("click", (event) => {
  const th = event.target.closest("th[data-sort]");
  if (!th) return;
  const key = th.dataset.sort;
  if (volumeClockState.sort.key === key) volumeClockState.sort.dir = volumeClockState.sort.dir === "asc" ? "desc" : "asc";
  else volumeClockState.sort = { key, dir: VOLUME_CLOCK_LOW_FIRST.has(key) ? "asc" : "desc" };
  renderVolumeClock();
});
document.querySelector("#volume-clock-refresh")?.addEventListener("click", async (event) => {
  const button = event.currentTarget;
  const status = document.querySelector("#volume-clock-status");
  button.disabled = true;
  try {
    const response = await fetch("/api/volume-clock/refresh", { method: "POST" });
    const body = await response.json().catch(() => ({}));
    if (status) status.textContent = body.started === false ? (body.detail || "The volume clock is being measured already.") : "Measuring the volume clock; the table fills in when it is done.";
  } catch (error) {
    if (status) status.textContent = "The volume clock did not reach the desk. Try the button again.";
  } finally {
    button.disabled = false;
  }
});

// Instruments (owner, 2026-12-18): every research instrument and where it stands, from GET /api/instruments.
// The desk's order is the owner's: win rate first, then more trades, the waiting time last; a click re-sorts.
const instrumentsState = { sort: { key: "best_win_rate", dir: "desc" } };
const INSTRUMENTS_LOW_FIRST = new Set(["root", "best_id", "waiting_days"]);

function instrumentsValue(row, key) {
  if (key === "has_passing" || key === "under_bar_now") return row[key] ? 1 : 0;
  if (key === "best_id") return row.best_title || row.best_id || "";
  return row[key] ?? null;
}

// One instrument of GET /api/instruments: {root, has_passing, rows, best_id, best_title, best_contract, best_timeframe,
// best_win_rate, best_trades, best_passes, last_remeasured, under_bar_now (a count of rows), last_touched, last_by,
// waiting_days, in_round, next}. The row opens the best strategy's script.
function instrumentRow(row) {
  const root = String(row.root || "");
  const best = row.best_title || row.best_id || "";
  const under = Number(row.under_bar_now) || 0;
  const rows = Number(row.rows) || 0;
  return `<tr${row.best_id ? ` data-library="${escapeHtml(row.best_id)}" data-contract="${escapeHtml(row.best_contract || `${root}1!`)}"` : ""}>
    <td>${escapeHtml(root)}${row.in_round === false ? "<small>not in the round</small>" : row.next != null ? `<small>next #${escapeHtml(String(row.next))} in the round</small>` : ""}</td>
    <td>${row.has_passing ? `<span class="recent-good">Yes</span>` : `<span class="recent-warn">None yet</span>`}${rows ? `<small>${rows} ${rows === 1 ? "row" : "rows"} filed</small>` : ""}</td>
    <td>${escapeHtml(best)}${row.best_timeframe ? `<small>${escapeHtml(row.best_timeframe)}${row.best_id && row.best_passes === false ? " · does not pass the boxes" : ""}</small>` : ""}</td>
    <td>${row.best_win_rate == null ? "" : `${row.best_win_rate}%`}</td>
    <td>${row.best_trades ?? ""}</td>
    <td>${under ? `<span class="recent-bad">${under} under the bar</span>` : row.last_remeasured ? `<span class="recent-good">Meets the boxes</span>` : ""}</td>
    <td>${escapeHtml(row.last_remeasured || "")}</td>
    <td>${escapeHtml(row.last_touched || "")}${row.last_by ? `<small>${escapeHtml(String(row.last_by))}</small>` : ""}</td>
    <td>${row.waiting_days == null ? "" : `${row.waiting_days} ${Number(row.waiting_days) === 1 ? "day" : "days"}`}</td>
  </tr>`;
}

function renderInstruments() {
  const body = document.querySelector("#instruments-table tbody");
  const status = document.querySelector("#instruments-status");
  if (!body) return;
  const rows = state.instruments;
  const note = sideTableNote(rows, "The instrument round");
  if (note) {
    body.innerHTML = "";
    if (status) status.textContent = note;
    return;
  }
  // The owner's order first, so rows equal on the clicked column keep it (the sort is stable).
  const shown = (rows || []).slice().sort((a, b) => ((b.best_win_rate ?? -1) - (a.best_win_rate ?? -1)) || ((b.best_trades ?? -1) - (a.best_trades ?? -1)) || ((a.waiting_days ?? 1e9) - (b.waiting_days ?? 1e9)));
  sortBy(shown, instrumentsState.sort, instrumentsValue);
  markSorted("#instruments-table", instrumentsState.sort);
  body.innerHTML = shown.map(instrumentRow).join("");
  if (status) {
    const passing = shown.filter((row) => row.has_passing).length;
    status.textContent = shown.length
      ? `${shown.length} instruments; ${passing} with a passing strategy, ${shown.length - passing} without. The creation team takes an instrument without one first, then the one that has waited longest.`
      : "No instrument is listed yet.";
  }
}

document.querySelector("#instruments-table")?.addEventListener("click", (event) => {
  const th = event.target.closest("th[data-sort]");
  if (th) {
    const key = th.dataset.sort;
    if (instrumentsState.sort.key === key) instrumentsState.sort.dir = instrumentsState.sort.dir === "asc" ? "desc" : "asc";
    else instrumentsState.sort = { key, dir: INSTRUMENTS_LOW_FIRST.has(key) ? "asc" : "desc" };
    renderInstruments();
    return;
  }
  const row = event.target.closest("tr[data-library]");
  if (row) openStrategy(row.dataset.library, "library", row.dataset.contract);
});
document.querySelector("#indicators-search").addEventListener("input", renderIndicators);
document.querySelector("#indicators-kind").addEventListener("change", renderIndicators);
document.querySelector("#indicators-table").addEventListener("click", (event) => {
  const row = event.target.closest("tr[data-indicator]");
  if (row) openStrategy(row.dataset.indicator, "indicators");
});

document.querySelector("#chart-timeframe").addEventListener("change", (event) => {
  const chart = state.charts.find((item) => item.id === state.chartId) || state.charts[0];
  if (!chart) return;
  chart.timeframe = event.target.value;
  chart.follow = true;
  chart.ahead = 0;
  chart.start = 0;
  state.chartData = null;
  ensureChart();
});
document.querySelector("#chart-zoom-in").addEventListener("click", () => zoomChart(-1));
document.querySelector("#chart-zoom-out").addEventListener("click", () => zoomChart(1));
document.querySelector("#chart-tabs").addEventListener("click", (event) => {
  const close = event.target.closest("[data-close]");
  if (close) {
    if (state.charts.length < 2) return;
    const index = state.charts.findIndex((item) => item.id === close.dataset.close);
    if (index < 0) return;
    const removed = state.charts.splice(index, 1)[0];
    if (state.chartId === removed.id) {
      state.chartId = state.charts[Math.max(0, index - 1)].id;
      state.chartData = null;
    }
    ensureChart();
    return;
  }
  const tab = event.target.closest("[data-chart]");
  if (!tab) return;
  state.chartId = tab.dataset.chart;
  state.chartData = null;
  ensureChart();
});
document.querySelector("#chart-add").addEventListener("click", () => {
  document.querySelector("#chart-open").hidden = false;
});
document.querySelector("#chart-open").addEventListener("submit", (event) => {
  event.preventDefault();
  const form = event.target;
  const contract = form.contract.value;
  const timeframe = form.timeframe.value;
  const id = `${contract}-${timeframe}-${Date.now()}`;
  state.charts.push({ id, contract, timeframe });
  state.chartId = id;
  form.hidden = true;
  ensureChart();
});
document.querySelector("#chart-scroll").addEventListener("input", (event) => {
  const chart = state.charts.find((item) => item.id === state.chartId);
  if (!chart || !state.chartData) return;
  placeChart(chart, Number(event.target.value));
  drawCandles(state.chartData);
});
const chartCanvas = document.querySelector("#chart-canvas");
chartCanvas.addEventListener("wheel", (event) => {
  if (state.channel !== "chart" || !state.chartData) return;
  if (event.ctrlKey || event.metaKey) {
    event.preventDefault();
    zoomChart(event.deltaY > 0 ? 1 : -1);
    return;
  }
  event.preventDefault();
  const chart = state.charts.find((item) => item.id === state.chartId);
  const bar = document.querySelector("#chart-scroll");
  if (!chart || !bar || bar.disabled) return;
  const delta = Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.deltaY;
  const step = delta > 0 ? 12 : -12;
  placeChart(chart, (chart.start || 0) + step);
  drawCandles(state.chartData);
}, { passive: false });
chartCanvas.addEventListener("pointerdown", (event) => {
  const chart = state.charts.find((item) => item.id === state.chartId);
  // A chart still loading has no place yet: a drag then would start from its oldest bar.
  if (!chart || !state.chartData || state.chartData.contract !== chart.contract || state.chartData.timeframe !== chart.timeframe) return;
  chartCanvas.setPointerCapture(event.pointerId);
  state.chartDrag = { x: event.clientX, start: chart.start || 0 };
});
chartCanvas.addEventListener("pointermove", (event) => {
  if (!state.chartDrag || !state.chartData) return;
  const chart = state.charts.find((item) => item.id === state.chartId);
  const bar = document.querySelector("#chart-scroll");
  if (!chart || !bar) return;
  const bars = Math.round((state.chartDrag.x - event.clientX) / (state.chartSlot || 8));
  placeChart(chart, state.chartDrag.start + bars);
  drawCandles(state.chartData);
});
chartCanvas.addEventListener("pointerup", () => {
  state.chartDrag = null;
});
const chartStage = document.querySelector(".chart-stage");
if (chartStage && window.ResizeObserver) {
  let chartFit = "";
  new ResizeObserver(() => {
    if (state.channel !== "chart") return;
    const next = `${chartStage.clientWidth}x${chartStage.clientHeight}`;
    if (next === chartFit) return;
    chartFit = next;
    fitChartCanvas();
    if (state.chartData) drawCandles(state.chartData);
  }).observe(chartStage);
}
document.querySelector("#chart-indicators").addEventListener("change", (event) => {
  const box = event.target.closest("input[data-indicator]");
  if (!box) return;
  const chart = state.charts.find((item) => item.id === state.chartId);
  if (!chart) return;
  if (!chart.indicators) chart.indicators = { volume: true, macd: true, delta: true };
  chart.indicators[box.dataset.indicator] = box.checked;
  if (state.chartData) drawCandles(state.chartData);
});

document.querySelector("#lab-run").addEventListener("click", runLab);
document.querySelector("#rnd-run").addEventListener("click", runLab);
document.querySelector("#rnd-report").addEventListener("click", askBacktestReport);

function pressEngineButton(button, path, label) {
  const card = button.closest("[data-engine]");
  const id = card && card.dataset.engine;
  if (!id || button.dataset.sent === "1") return;
  button.dataset.sent = "1";
  button.disabled = false;
  button.textContent = label;
  fetch(`/api/engines/${id}/${path}`, { method: "POST", keepalive: true }).catch(() => {}).finally(() => {
    window.setTimeout(() => {
      button.dataset.sent = "";
      button.disabled = false;
      button.textContent = path === "skip" ? "Skip" : "Restart";
    }, 280);
  });
}

const hoodGrid = document.querySelector("#hood-grid");
hoodGrid.addEventListener("pointerdown", (event) => {
  if (event.button !== 0) return;
  const skip = event.target.closest(".hood-skip:not(.hood-restart)");
  const restart = event.target.closest(".hood-restart");
  const button = skip || restart;
  if (!button) return;
  event.preventDefault();
  pressEngineButton(button, skip ? "skip" : "restart", skip ? "Skipping" : "Restarting");
});
hoodGrid.addEventListener("click", (event) => {
  const skip = event.target.closest(".hood-skip:not(.hood-restart)");
  const restart = event.target.closest(".hood-restart");
  const button = skip || restart;
  if (!button) return;
  pressEngineButton(button, skip ? "skip" : "restart", skip ? "Skipping" : "Restarting");
});

const acceptanceForm = document.querySelector("#acceptance-rules");
acceptanceForm.addEventListener("focusin", () => {
  acceptanceForm.dataset.editing = "1";
});
// renderAcceptance returns early while the owner edits, so the pace line and the table listen here.
acceptanceForm.addEventListener("input", () => renderAcceptancePace(acceptanceForm));
acceptanceForm.addEventListener("change", () => renderAcceptancePace(acceptanceForm));
// The sentence under the form after a save, from what the desk answered. A number the desk did not send back is left out.
function acceptanceSaved(rules) {
  const on = [];
  if (rules.use_profit) on.push(`it makes more than ${wholeDollars(rules.min_profit)} a year (${wholeDollars(Number(rules.min_profit) / 12)} a month)`);
  if (rules.risk_cap != null) on.push(`it risks no more than ${wholeDollars(rules.risk_cap)} on one trade`);
  if (rules.use_drawdown !== false && rules.max_fall != null) on.push(`its drawdown stays inside ${wholeDollars(rules.max_fall)}`);
  if (rules.use_factor) on.push(`its profit factor is above ${rules.profit_factor}`);
  if (rules.use_win_rate) on.push(`at least ${rules.win_rate}% of its trades win`);
  if (rules.use_trades !== false) on.push(`it takes at least ${rules.min_trades} trades a year`);
  // The one-shot 2-to-1 rules (owner, 2026-12-18); a desk that does not send them yet says nothing about them.
  if (rules.use_bracket && rules.bracket != null) on.push(`its target is at least ${rules.bracket} times its stop`);
  if (rules.use_stop_cap && rules.stop_cap != null) on.push(`no stop is above ${wholeDollars(rules.stop_cap)} on a full-size contract`);
  if (rules.use_realised && rules.realised != null) on.push(`its average win is at least ${rules.realised} times its average loss`);
  if (rules.use_active_days && rules.active_days != null) on.push(`it trades on at least ${rules.active_days}% of the trading days`);
  if (rules.use_older && rules.older_up != null) on.push(`it made money in at least ${rules.older_up} of the 3 older periods research never tunes on`);
  if (rules.use_shape) on.push(`it keeps the shape: ${shapeRuleText()}`);
  const size = rules.max_micros != null
    ? ` The dollars are at the solved size, at most ${rules.max_micros} micros${rules.micro_commission == null ? "" : ` at ${money(rules.micro_commission)} a side`}.`
    : "";
  const kept = ["risk_cap", "max_fall", "micro_commission", "max_micros"].every((name) => rules[name] != null)
    ? ""
    : " The desk that answered does not keep the risk, drawdown, commission and micro boxes yet. They take effect after it restarts.";
  return `Saved. A strategy is filed when ${on.join(", ") || "it makes a profit"}.${size} Each test needs its share of the profit and the trades, as the table shows. The search steers by profit / drawdown.${kept}`;
}

acceptanceForm.addEventListener("invalid", (event) => {
  event.preventDefault();
  const note = document.querySelector("#acceptance-note");
  if (!note) return;
  note.classList.remove("saved");
  note.textContent = "Those numbers were not saved. Use a profit of 0 or more, a profit factor above 0, a win rate from 0 to 100, at least 1 trade, a risk on one trade and a drawdown above 0, a commission of 0 or more, 1 to 100 micros, a bracket of 1 or more, a stop cap from $10 to $1,000, and a realised ratio above 0.";
}, true);
acceptanceForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  const note = document.querySelector("#acceptance-note");
  if (!form.reportValidity()) return;
  // The eight numbers and the five boxes, under the names book.save_strategy_acceptance reads.
  const body = {};
  ACCEPTANCE_NUMBERS.forEach((name) => {
    body[name] = Number(form[name].value);
  });
  ACCEPTANCE_BOXES.forEach((name) => {
    body[name] = form[name].checked;
  });
  let response;
  let payload = {};
  try {
    response = await fetch("/api/strategy-acceptance", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    payload = await response.json().catch(() => ({}));
  } catch (error) {
    if (note) {
      note.classList.remove("saved");
      note.textContent = "The acceptance numbers were not saved.";
    }
    return;
  }
  const saved = payload.strategy_acceptance;
  if (response.ok && saved) {
    state.book.strategy_acceptance = saved;
    form.dataset.stamp = acceptanceStamp(saved);
    fillAcceptance(form, saved);
    renderAcceptancePace(form);
    if (note) {
      note.classList.add("saved");
      note.textContent = acceptanceSaved(saved);
    }
    // Only a save ends the edit: after a refusal the table keeps following what is typed.
    delete form.dataset.editing;
  } else if (note) {
    note.classList.remove("saved");
    // A refused field list (HTTP 422) is not a sentence, so only the desk's own sentence is shown.
    note.textContent = typeof payload.detail === "string" && payload.detail ? payload.detail : "The acceptance numbers were not saved.";
  }
  state.paint = "";
  refresh();
});

const rulesForm = document.querySelector("#account-rules");
if (rulesForm) {
rulesForm.addEventListener("focusin", () => {
  rulesForm.dataset.editing = "1";
});
rulesForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  const response = await fetch("/api/account-rules", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      account: form.account.value.trim(),
      size: Number(form.size.value),
      profit_target: Number(form.profit_target.value),
      max_drawdown: Number(form.max_drawdown.value),
      trailing: form.trailing.checked,
      max_contracts: Number(form.max_contracts.value),
    }),
  });
  const payload = await response.json().catch(() => ({}));
  const note = document.querySelector("#account-rules-note");
  if (note) note.textContent = response.ok ? "The floor trader has these account rules." : (payload.detail || "The account rules were not saved.");
  delete form.dataset.stamp;
  delete form.dataset.editing;
  state.paint = "";
  refresh();
});
}

const leaderList = document.querySelector("#leader-list");
if (leaderList) leaderList.addEventListener("click", async (event) => {
  const script = event.target.closest("[data-script]");
  if (script) {
    openStrategy(script.dataset.script);
    return;
  }
  const button = event.target.closest("[data-run]");
  if (!button) return;
  const card = button.closest(".leader-card");
  const account = card.querySelector("[data-account]").value.trim();
  const response = await fetch("/api/running", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id: card.dataset.id, account, enabled: button.dataset.run === "start" }),
  });
  const payload = await response.json().catch(() => ({}));
  const note = document.querySelector("#leader-note");
  if (note) {
    note.textContent = response.ok
      ? (button.dataset.run === "start" ? `${account} is running that strategy.` : "That strategy is stopped.")
      : (payload.detail || "That strategy was not changed.");
  }
  delete leaderList.dataset.stamp;
  state.paint = "";
  refresh();
});

document.querySelector("#active-add").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    for (const card of document.querySelectorAll("#active-list .active-card")) {
      if (activeSaveTimers.has(card.dataset.id)) await flushCardSave(card);
    }
    const payload = await activeRequest("/api/active-strategies/add", { id: `strategy-${Date.now()}`, account: "paper", instrument: "ES1!", timeframe: "5m" }, "The card was not added.");
    if (payload) {
      showActive(payload.strategies);
      const note = document.querySelector("#active-note");
      if (note) note.textContent = "Added a card. Paste a Pine strategy into it.";
    }
  } finally {
    button.disabled = false;
  }
});

document.querySelector("#active-list").addEventListener("input", (event) => {
  const card = event.target.closest(".active-card");
  if (!card) return;
  if (event.target.matches("textarea")) {
    activeDrafts.set(card.dataset.id, event.target.value);
    armStart(card);
    paintCardHeading(card);
  }
  queueCardSave(card);
});
document.querySelector("#active-list").addEventListener("change", (event) => {
  const card = event.target.closest(".active-card");
  if (card && event.target.matches("[data-contract], [data-frame]")) {
    paintCardHeading(card);
    queueCardSave(card, 0);
  }
});
document.querySelector("#active-list").addEventListener("focusout", () => {
  setTimeout(() => {
    const list = document.querySelector("#active-list");
    if (list?.dataset.held && !list.contains(document.activeElement)) {
      delete list.dataset.held;
      delete list.dataset.stamp;
      renderActive();
    }
  }, 0);
});

document.querySelector("#active-list").addEventListener("click", async (event) => {
  const card = event.target.closest(".active-card");
  if (!card) return;
  if (event.target.matches("[data-remove]")) {
    clearTimeout(activeSaveTimers.get(card.dataset.id));
    activeSaveTimers.delete(card.dataset.id);
    event.target.disabled = true;
    const payload = await activeRequest(`/api/active-strategies/${encodeURIComponent(card.dataset.id)}/remove`, null, "The card was not removed.");
    if (payload) {
      activeDrafts.delete(card.dataset.id);
      showActive(payload.strategies);
      const note = document.querySelector("#active-note");
      if (note) note.textContent = "Removed the card.";
    } else {
      event.target.disabled = false;
    }
  }
  if (event.target.matches("[data-submit]")) {
    clearTimeout(activeSaveTimers.get(card.dataset.id));
    activeSaveTimers.delete(card.dataset.id);
    await saveCard({ ...cardFromDom(card), locked: true });
  }
  if (event.target.matches("[data-start]")) {
    event.target.disabled = true;
    const saved = await flushCardSave(card);
    if (!saved) {
      armStart(card);
      return;
    }
    await postExecution(`/api/execution/${encodeURIComponent(card.dataset.id)}/start`);
  }
  if (event.target.matches("[data-stop]")) {
    const slot = (state.book.executing || []).find((row) => row.id === card.dataset.id);
    const live = slot?.position?.mode === "live";
    const open = slot?.position ? (live ? " The trade open on your account is not closed by this." : " The open paper trade is closed first.") : "";
    if (!window.confirm(`Stop executing ${slot?.title || "this strategy"}?${open}`)) return;
    event.target.disabled = true;
    await postExecution(`/api/execution/${encodeURIComponent(card.dataset.id)}/stop`);
  }
});

// ===== Trade an account: one account, one strategy, one On/Off switch (owner, 2026-12-24) =====
// It has its own request and its own two-second timer. The page's main refresh waits for four slow requests, and an
// old On or Off must never stay on the screen as if it were current.
const TRADER_EVERY = 2000;
const TRADER_STALE = 12000;
const traderState = { view: null, at: 0, failed: "", loading: false, busy: "", turn: 0, editing: false, noted: null, sort: { key: "exit_time", dir: "desc" } };

function traderFresh() {
  return Boolean(traderState.view) && Date.now() - traderState.at < TRADER_STALE;
}

function traderPrice(value) {
  if (value == null || value === "" || !Number.isFinite(Number(value))) return "none";
  return Number(value).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function traderSize(contract) {
  return /^(MNQ|MES|MGC|MYM|M2K)/.test(contract) ? `${contract} (micro, a tenth of the full size)` : `${contract} (full size)`;
}

function traderStrategy(view, id) {
  return (view.strategies || []).find((row) => row.id === id) || null;
}

function traderWhere(view) {
  return view?.paper ? "TradingView" : "TradingView or NinjaTrader";
}

function traderHeld(trade) {
  return `${trade.side === "long" ? "Long" : "Short"} ${trade.qty} ${trade.contract} from ${traderPrice(trade.price)}`;
}

function traderRisk(view, form) {
  // The most one trade is planned to lose, from the script's own stop. The desk sends it as strategies[].stop_dollars.
  const each = traderStrategy(view, form.strategy_id)?.stop_dollars?.[form.contract];
  const count = Number(form.qty);
  if (!each || !Number.isInteger(count) || count < 1) return "";
  return `One trade can lose about ${money(each * count).replace(/\.00$/, "")} at the strategy's widest stop, before fees: ${count} ${form.contract}.`;
}

function traderOnWords(view) {
  const strategy = traderStrategy(view, view.strategy_id);
  const risk = traderRisk(view, view);
  return [
    view.paper ? "Turn on trading on TradingView's paper account?" : "Turn on trading with real money?",
    "",
    ...(view.paper ? [] : [`Account: ${view.account}`]),
    `Signals: ${view.source === "desk" ? "the desk's own run" : "TradingView's alerts"}`,
    `Strategy: ${strategy ? `${strategy.title}, ${strategy.timeframe}` : "the saved strategy"}`,
    `Size: ${view.qty} ${traderSize(view.contract)}`,
    view.daily_loss ? `Most to lose in a day: ${money(view.daily_loss)}` : "Most to lose in a day: no limit",
    ...(risk ? [risk] : []),
    "",
    view.paper
      ? "TradingView's play money is used, not yours. The program presses the buttons in your TradingView window."
      : "Turn off any TradingView alert that sends this strategy's orders to a broker, or each trade goes in twice. The one that goes to this desk stays on.",
  ].join("\n");
}

function traderTrialWords(view) {
  const { contract, points, dollars } = view.trial;
  return [
    view.paper ? "Try one small trade on TradingView's paper account?" : "Try one small trade with real money?",
    "",
    ...(view.paper ? [] : [`Account: ${view.account}`]),
    `The program buys 1 ${contract} at the market now, with a stop and a target ${points} points away, and closes it about 20 seconds later.`,
    view.paper ? "It uses TradingView's play money." : `Its stop can lose about ${money(dollars).replace(/\.00$/, "")}, plus fees.`,
  ].join("\n");
}

function traderOffWords(view) {
  return [
    "Turn off and leave the trade open?",
    "",
    `${traderHeld(view.trade)} stays open. ${view.trade.stop_working ? "Its stop and target stay in place, but the" : "This page cannot see its stop at the broker, so look at it in TradingView. The"} desk will not close it, not even at the end of the day.`,
    "",
    "To close it now, press Cancel, then press Close the trade and turn off.",
  ].join("\n");
}

function traderCloseWords(view) {
  if (!view.trade) return "Turn off, and close any trade the desk has just opened?";
  return `Close the trade now${view.on ? " and turn off" : ""}?\n\n${traderHeld(view.trade)} is closed at the market price.`;
}

function traderTiles(view) {
  const tile = (name, value, small = "", tone = "") => `<div class="trades-tile"><small>${escapeHtml(name)}</small><strong class="${tone}">${escapeHtml(value)}</strong>${small ? `<small>${escapeHtml(small)}</small>` : ""}</div>`;
  const tone = (value) => (Number(value) > 0 ? "trader-up" : Number(value) < 0 ? "trader-down" : "");
  const tiles = [];
  const trade = view.trade;
  if (trade) {
    tiles.push(tile("Open trade", traderHeld(trade), [trade.signal, `since ${String(trade.time || "").slice(11, 16)} ET`].filter(Boolean).join(", ")));
    tiles.push(tile("Open profit or loss", trade.pnl == null ? "no price" : signedMoney(trade.pnl), trade.last == null ? "" : `price now ${traderPrice(trade.last)}`, tone(trade.pnl)));
    tiles.push(tile("Stop", traderPrice(trade.stop), trade.stop_working === true ? "working at the broker" : trade.stop_working === false ? "not seen at the broker yet" : "", trade.stop_working === false ? "trader-down" : ""));
    tiles.push(tile("Target", traderPrice(trade.limit)));
  } else if (view.on && view.price != null) {
    tiles.push(tile("Price now", traderPrice(view.price)));
  }
  const count = view.today?.trades || 0;
  if (view.on || trade || count) {
    tiles.push(tile("Today on this account", signedMoney(view.today?.pnl ?? 0), `${count} closed ${count === 1 ? "trade" : "trades"}`, tone(view.today?.pnl)));
    if (view.loss_left != null) tiles.push(tile("Left to lose today", money(Math.max(0, view.loss_left)), view.loss_left <= 0 ? "limit reached, no new trades" : "", view.loss_left <= 0 ? "trader-down" : ""));
  }
  return tiles.join("");
}

function traderChecks(view) {
  // One that holds nothing up, such as a closed NinjaTrader, is a remark and nothing to fix.
  const kind = (check) => (check.ok ? "yes" : check.blocks ? "no" : "note");
  return (view.checks || []).map((check) => `<li data-ok="${kind(check)}"><span class="alert-dot" aria-hidden="true"></span>${kind(check) === "no" ? "<strong>Fix:</strong> " : ""}${escapeHtml(check.text || check.key || "")}</li>`).join("");
}

function traderHistory(rows, sort) {
  const shown = [...rows];
  sortBy(shown, sort, (row, key) => row[key]);
  return shown.map((row) => `<tr><td>${escapeHtml(String(row.exit_time || "").slice(5, 16))}</td><td>${row.side === "long" ? "Long" : "Short"} ${escapeHtml(row.qty)} ${escapeHtml(row.contract)}</td><td>${traderPrice(row.entry)}</td><td>${traderPrice(row.exit)}</td><td>${escapeHtml(row.why || "")}</td><td class="${pnlClass(row.pnl)}">${signedMoney(row.pnl)}</td></tr>`).join("");
}

function traderPractice(rows) {
  return rows.map((row) => `<li>${escapeHtml(String(row.time || "").slice(5, 16))} ET: ${escapeHtml(row.text || `${row.side === "buy" ? "Buy" : "Sell"} for ${row.signal || "an entry"}. Wanted ${traderPrice(row.asked)}, the price was ${traderPrice(row.price)}.`)}</li>`).join("");
}

function traderChoices(rows, chosen, blank) {
  const known = rows.some((row) => row.value === chosen);
  return [`<option value="" ${known ? "" : "selected"}>${escapeHtml(blank)}</option>`, ...rows.map((row) => `<option value="${escapeHtml(row.value)}" ${row.value === chosen ? "selected" : ""}>${escapeHtml(row.text)}</option>`)].join("");
}

function traderTyped() {
  const boxes = document.querySelector("#trader-form").elements;
  const loss = boxes.daily_loss.value.trim();
  return {
    source: boxes.source.value,
    paper: boxes.kind.value === "paper",
    account: boxes.account.value.trim(),
    strategy_id: boxes.strategy_id.value,
    contract: boxes.contract.value,
    qty: Number(boxes.qty.value),
    daily_loss: loss === "" ? null : Number(loss),
  };
}

function traderText(selector, text) {
  // Written only when it changes, so a screen reader does not read the same line out every two seconds.
  const line = document.querySelector(selector);
  if (line.textContent !== text) line.textContent = text;
  line.hidden = !text;
}

function traderHtml(selector, html) {
  const box = document.querySelector(selector);
  if (box.dataset.stamp === html) return;
  box.dataset.stamp = html;
  box.innerHTML = html;
}

function traderAbout() {
  // What a note under the boxes can speak of.
  const view = traderState.view;
  return [view?.on, view?.turn, view?.missing, view?.problem, view?.program?.running, view?.trade?.time, view?.trades?.[0]?.exit_time].join("|");
}

function endTraderNote() {
  // A note goes after a minute, or once what it speaks of has changed and there was time to read it.
  const noted = traderState.noted;
  if (!noted || traderState.busy || traderState.editing) return;
  const age = Date.now() - noted.at;
  if (age > 60000 || (age > 10000 && noted.about !== traderAbout())) traderNote("");
}

function traderNote(text, tone = "") {
  traderState.noted = text ? { at: Date.now(), about: traderAbout() } : null;
  const note = document.querySelector("#trader-note");
  note.classList.toggle("saved", tone === "good");
  note.classList.toggle("trader-down", tone === "bad");
  traderText("#trader-note", text);
}

function paintTraderContracts(view, chosen) {
  const strategy = traderStrategy(view, document.querySelector("#trader-form").elements.strategy_id.value);
  const rows = (strategy?.contracts || []).map((contract) => ({ value: contract, text: traderSize(contract) }));
  traderHtml("#trader-form [name=contract]", traderChoices(rows, chosen, strategy ? "Choose the contract" : "Choose a strategy first"));
}

function paintTraderKind() {
  const boxes = document.querySelector("#trader-form").elements;
  const own = boxes.kind.value !== "paper";
  // The paper account trades the alerts that are written for one of the owner's accounts, so its name counts there too.
  const alerts = boxes.source.value === "alerts";
  document.querySelector("#trader-named").hidden = !own && !alerts;
  traderText("#trader-named span", own ? "Its name" : "Account named in the alert");
  boxes.account.required = own || alerts;
}

function traderScreen(view) {
  // What TradingView is signed in to, when that is not the account in the boxes. Its name can be taken over.
  const seen = view.on_screen;
  if (!seen?.broker || view.on || view.trade) return { text: "", take: null };
  const boxes = traderTyped();
  const paper = seen.broker === "Paper Trading";
  const same = paper ? boxes.paper : !boxes.paper && boxes.account.toLowerCase() === String(seen.name || "").toLowerCase();
  if (same || (!paper && !seen.name)) return { text: "", take: null };
  // TradingView cuts a long name and puts … behind it: that one has to be typed. The desk takes no name with the other signs.
  const whole = paper || !/[…<>"\\]/.test(seen.name);
  return { text: `TradingView is signed in to ${paper ? "its paper account" : `${seen.name} at ${seen.broker}`} now.`, take: whole ? { paper, account: paper ? "" : seen.name } : null };
}

function paintTraderScreen(view) {
  const { text, take } = traderScreen(view);
  traderText("#trader-screen span", text);
  document.querySelector("#trader-screen").hidden = !text;
  document.querySelector("#trader-take").hidden = !take || document.querySelector("#trader-fields").disabled;
}

function paintTraderForm(view) {
  const boxes = document.querySelector("#trader-form").elements;
  const fixed = view.on || view.closing;
  document.querySelector("#trader-fields").disabled = Boolean(fixed || view.here === false || traderState.busy);
  if (fixed) traderState.editing = false;
  // The lists follow the strategy cards also while something in the boxes is not saved yet. What is chosen stays chosen.
  const chosen = traderState.editing ? { strategy_id: boxes.strategy_id.value, contract: boxes.contract.value } : view;
  traderHtml("#trader-form [name=strategy_id]", traderChoices((view.strategies || []).map((row) => ({ value: row.id, text: `${row.title}, ${row.timeframe}` })), chosen.strategy_id, "Choose a strategy"));
  paintTraderContracts(view, chosen.contract);
  if (!traderState.editing) {
    traderHtml("#trader-accounts", (view.accounts || []).map((name) => `<option value="${escapeHtml(name)}"></option>`).join(""));
    const saved = { source: view.source || "alerts", kind: view.paper ? "paper" : "own", account: view.named || "", qty: view.qty ?? 1, daily_loss: view.daily_loss ?? "" };
    for (const [name, value] of Object.entries(saved)) if (boxes[name].value !== String(value)) boxes[name].value = String(value);
    boxes.qty.max = String(view.max_qty || "");
  }
  paintTraderKind();
  paintTraderScreen(view);
  traderText("#trader-risk", traderRisk(view, traderState.editing ? traderTyped() : view));
}

function paintTrader() {
  const box = document.querySelector("#account-trader");
  if (!box || state.channel !== "active") return;
  const view = traderState.view;
  const fresh = traderFresh();
  const here = view?.here !== false;
  box.dataset.level = fresh ? view.status.level : traderState.failed ? "bad" : "unknown";
  const heard = traderState.at ? ` It last answered at ${new Date(traderState.at).toLocaleTimeString("en-US")}.` : "";
  const lost = traderState.failed === "404"
    ? "The desk has to be restarted before this works."
    : `This page cannot tell whether the account is being traded. Look in ${traderWhere(view)}.${heard}`;
  traderText("#trader-title", fresh ? view.status.title : traderState.failed ? "The desk is not answering" : "Asking the desk…");
  // The red box holds what the owner has to act on. The plain line holds everything else.
  const urgent = fresh ? view.status.level === "bad" && view.status.detail : traderState.failed && lost;
  traderText("#trader-alert", urgent || "");
  traderText("#trader-detail", urgent || !fresh ? "" : [view.status.detail, !view.on && view.missing && view.strategy_id ? `Before you can turn it on: ${view.missing}` : ""].filter(Boolean).join(" "));
  for (const [id, chosen] of [["#trader-off", fresh && !view.on], ["#trader-on", fresh && view.on]]) {
    const button = document.querySelector(id);
    button.classList.toggle("on", Boolean(chosen));
    button.setAttribute("aria-pressed", String(Boolean(chosen)));
  }
  // Off and Close stay pressable while another request is waiting, and when the desk is slow: an On that got no answer
  // can still land. On does not. While a trade is being closed, a plain Off would call that off.
  document.querySelector("#trader-on").disabled = !fresh || !here || view.on || view.closing || Boolean(traderState.busy);
  document.querySelector("#trader-off").disabled = !view || !here || (fresh && view.closing);
  const again = document.querySelector("#trader-again");
  again.hidden = !(fresh && here && view.on && view.problem);
  again.disabled = Boolean(traderState.busy) || Boolean(view?.trade);
  const trial = document.querySelector("#trader-trial");
  trial.hidden = !(fresh && here && view.on && !view.problem && !view.trade && !view.closing && view.trial);
  trial.disabled = Boolean(traderState.busy) || !view?.program?.running;
  const close = document.querySelector("#trader-close");
  close.hidden = !(view && here && (view.on || view.trade || view.closing));
  close.disabled = Boolean(view?.closing) || traderState.busy === "close";
  const label = view && !view.on ? "Close the trade" : "Close the trade and turn off";
  if (close.textContent !== label) close.textContent = label;
  if (!view) return;
  const tiles = fresh ? traderTiles(view) : "";
  traderHtml("#trader-tiles", tiles);
  document.querySelector("#trader-tiles").hidden = !tiles;
  paintTraderForm(view);
  endTraderNote();
  if (!here) traderNote("Open the desk on its own computer to change this.");
  else if (traderState.editing && !document.querySelector("#trader-note").textContent) traderNote("Not saved yet.");
  const checks = fresh && (view.on || view.program?.running) ? traderChecks(view) : "";
  traderHtml("#trader-checks", checks);
  document.querySelector("#trader-checks").hidden = !checks;
  document.querySelector("#trader-history").hidden = !(view.trades || []).length;
  traderHtml("#trader-trades tbody", traderHistory(view.trades || [], traderState.sort));
  markSorted("#trader-trades", traderState.sort);
  document.querySelector("#trader-practice").hidden = !(view.practice || []).length;
  traderHtml("#trader-practice ul", traderPractice(view.practice || []));
}

async function loadTrader() {
  if (traderState.loading || state.channel !== "active" || document.hidden) return;
  traderState.loading = true;
  const turn = traderState.turn;
  try {
    const response = await fetch("/api/account-trader", { cache: "no-store", signal: AbortSignal.timeout(10000) });
    if (!response.ok) throw new Error(String(response.status));
    const view = await response.json();
    // An answer that left before a press landed would show the switch the old way round.
    if (turn === traderState.turn) Object.assign(traderState, { view, at: Date.now(), failed: "" });
  } catch (error) {
    traderState.failed = error.message || "no answer";
  } finally {
    traderState.loading = false;
  }
  paintTrader();
}

async function postTrader(kind, path, body, waiting) {
  traderState.busy = kind;
  traderState.turn += 1;
  const mine = traderState.turn;
  traderNote(waiting);
  paintTrader();
  let view = null;
  let refused = "";
  try {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Desk-Page": "1" },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(20000),
    });
    const answer = await response.json().catch(() => ({}));
    if (response.ok) view = answer;
    else refused = typeof answer.detail === "string" ? answer.detail : "The desk refused that. Check the boxes.";
  } catch (error) {
    refused = kind === "close"
      ? `The desk did not answer. Look at the account now, and close the trade in ${traderWhere(traderState.view)} if it is still open.`
      : "The desk did not answer. Wait for the light above to show whether it is on or off.";
  }
  if (mine === traderState.turn) {
    traderState.busy = "";
    traderState.turn += 1;
    if (view) Object.assign(traderState, { view, at: Date.now(), failed: "" });
    traderNote(refused || (kind === "trial" ? "Asked for. Watch the TradingView window: it buys, then closes about 20 seconds later." : ""), refused ? "bad" : "");
    paintTrader();
  }
  state.paint = "";
  refresh();
  return view;
}

async function saveTrader() {
  if (!document.querySelector("#trader-form").reportValidity()) return false;
  const saved = await postTrader("save", "/api/account-trader", traderTyped(), "Saving…");
  if (!saved) return false;
  traderState.editing = false;
  paintTrader();
  traderNote("Saved.", "good");
  return true;
}

async function turnTraderOn() {
  // What is on the screen is what gets traded: boxes that are not saved yet are saved first.
  if (traderState.editing && !(await saveTrader())) return;
  const view = traderState.view;
  if (view.missing) return traderNote(view.missing, "bad");
  if (!window.confirm(traderOnWords(view))) return traderNote("");
  const { account, strategy_id, contract, qty, daily_loss, turn } = view;
  await postTrader("on", "/api/account-trader/switch", { on: true, turn, account, strategy_id, contract, qty, daily_loss }, "Turning on…");
}

async function tryTrader() {
  if (!window.confirm(traderTrialWords(traderState.view))) return;
  await postTrader("trial", "/api/account-trader/trial", {}, "Asking for one small trade…");
}

function takeTraderScreen() {
  const { take } = traderScreen(traderState.view);
  if (!take) return;
  const boxes = document.querySelector("#trader-form").elements;
  boxes.kind.value = take.paper ? "paper" : "own";
  if (!take.paper) boxes.account.value = take.account;
  traderState.editing = true;
  traderNote("Not saved yet.");
  paintTraderForm(traderState.view);
}

async function turnTraderOff(close) {
  const view = traderState.view || {};
  const words = close ? traderCloseWords(view) : view.trade ? traderOffWords(view) : "";
  if (words && !window.confirm(words)) return;
  await postTrader(close ? "close" : "off", "/api/account-trader/switch", { on: false, close }, close ? "Closing the trade…" : "Turning off…");
}

document.querySelector("#trader-form")?.addEventListener("submit", (event) => {
  event.preventDefault();
  saveTrader();
});
document.querySelector("#trader-form")?.addEventListener("input", (event) => {
  if (!traderState.view) return;  // the desk has not answered yet, and its first answer fills the boxes
  traderState.editing = true;
  if (event.target.name === "strategy_id") paintTraderContracts(traderState.view, document.querySelector("#trader-form").elements.contract.value);
  paintTraderKind();
  paintTraderScreen(traderState.view);
  traderNote("Not saved yet.");
  traderText("#trader-risk", traderRisk(traderState.view, traderTyped()));
});
document.querySelector("#trader-on")?.addEventListener("click", turnTraderOn);
document.querySelector("#trader-again")?.addEventListener("click", turnTraderOn);
document.querySelector("#trader-trial")?.addEventListener("click", tryTrader);
document.querySelector("#trader-take")?.addEventListener("click", takeTraderScreen);
document.querySelector("#trader-off")?.addEventListener("click", () => turnTraderOff(false));
document.querySelector("#trader-close")?.addEventListener("click", () => turnTraderOff(true));
document.querySelector("#trader-trades thead")?.addEventListener("click", (event) => {
  const key = event.target.closest("th[data-sort]")?.dataset.sort;
  if (!key) return;
  const { sort } = traderState;
  traderState.sort = { key, dir: sort.key === key && sort.dir === "desc" ? "asc" : "desc" };
  paintTrader();
});
document.addEventListener("visibilitychange", loadTrader);
setInterval(() => { paintTrader(); loadTrader(); }, TRADER_EVERY);

document.querySelector("#review").addEventListener("click", async () => {
  const response = await fetch("/api/review", { method: "POST" });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    document.querySelector("#meeting-note").textContent = body.detail || "The review did not start.";
  }
});

const chatBox = document.querySelector("#chat textarea[name=message]");
function sizeChatBox() {
  chatBox.style.height = "auto";
  chatBox.style.height = `${Math.min(chatBox.scrollHeight, 160)}px`;
}
chatBox.addEventListener("input", sizeChatBox);
chatBox.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    document.querySelector("#chat").requestSubmit();
  }
});

document.querySelector("#chat").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = event.target.message;
  const message = input.value.trim();
  if (!message) return;
  input.value = "";
  sizeChatBox();
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message, agent: document.querySelector("#chat-agent")?.value || "Portfolio Manager" }),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const log = document.querySelector("#chat-log");
    const line = document.createElement("p");
    line.className = "chat-line";
    line.textContent = body.detail || "The portfolio manager did not receive that.";
    log.appendChild(line);
  }
  state.paint = "";
  refresh();
});

refresh();
setInterval(refresh, 1200);

let lastGaugeScore = null;

function gaugeNumber(score) {
  return score.toFixed(2).replace(/0$/, "").replace(/\.0$/, "");
}

function renderGauge(row) {
  const gauge = document.querySelector("#sentiment-gauge");
  const needle = document.querySelector("#gauge-needle");
  const read = document.querySelector("#gauge-read");
  const value = document.querySelector("#gauge-value");
  const delta = document.querySelector("#gauge-delta");
  const detail = document.querySelector("#gauge-detail");
  if (!gauge || !needle || !read || !value || !delta || !detail || !row) return;
  const score = Number(row.score);
  const angle = Number.isFinite(score) ? (score / 10) * 180 - 90 : 0;
  needle.style.setProperty("--angle", `${angle}deg`);
  value.textContent = Number.isFinite(score) ? gaugeNumber(score) : "\u2014";
  if (lastGaugeScore !== null && Number.isFinite(score)) {
    const change = score - lastGaugeScore;
    delta.hidden = Math.abs(change) < 0.05;
    delta.textContent = gaugeNumber(Math.abs(change));
    delta.className = change > 0 ? "gauge-delta up" : "gauge-delta down";
  }
  if (Number.isFinite(score)) lastGaugeScore = score;
  gauge.dataset.lean = score < 4.5 ? "bear" : score > 5.5 ? "bull" : "flat";
  const session = row.session || {};
  const label = row.band ? `${row.band} ${score}` : "No reading";
  read.setAttribute("aria-label", label);
  read.title = session.start ? `${label}. Last session ${session.start} to ${session.end} ET` : label;
  detail.innerHTML = [row.bull, row.bear, row.risk].filter(Boolean).map((item) =>
    `<p><strong>${escapeHtml(item.name)}.</strong> ${escapeHtml(item.text)}</p>`
  ).join("") + `<p>${(row.sources || []).map((source) => `${escapeHtml(source.kind)}: ${escapeHtml(source.name)}`).join(". ")}</p>`;
}

async function loadGauge() {
  const read = document.querySelector("#gauge-read");
  try {
    const response = await fetch("/api/sentiment");
    if (!response.ok) throw new Error(String(response.status));
    renderGauge(await response.json());
  } catch (error) {
    const value = document.querySelector("#gauge-value");
    if (value) value.textContent = "\u2014";
    if (read) read.setAttribute("aria-label", "Sentiment unavailable");
  }
}

let meetingVoiceFrame = 0;
let meetingAudio = null;
let meetingAnalyser = null;
let meetingAudioContext = null;
let meetingAudioSource = null;

function attachMeetingAudio(audio) {
  meetingAudio = audio || null;
  if (!audio || meetingAudioSource) return;
  const Context = window.AudioContext || window.webkitAudioContext;
  if (!Context) return;
  meetingAudioContext = new Context();
  meetingAnalyser = meetingAudioContext.createAnalyser();
  meetingAnalyser.fftSize = 256;
  meetingAudioSource = meetingAudioContext.createMediaElementSource(audio);
  meetingAudioSource.connect(meetingAnalyser);
  meetingAnalyser.connect(meetingAudioContext.destination);
}

function paintMeetingVoice() {
  const room = document.querySelector("#meeting-room");
  const canvas = document.querySelector("#meeting-voice-canvas");
  if (!room || room.hidden || !canvas) return;
  const context = canvas.getContext("2d");
  const width = canvas.width;
  const height = canvas.height;
  context.clearRect(0, 0, width, height);
  context.fillStyle = "#000";
  context.fillRect(0, 0, width, height);
  const bars = 48;
  const gap = 4;
  const barWidth = (width - gap * (bars + 1)) / bars;
  const playing = Boolean(meetingAudio && !meetingAudio.paused && !meetingAudio.ended && meetingAnalyser);
  const samples = new Uint8Array(playing ? meetingAnalyser.fftSize : bars);
  if (playing) {
    if (meetingAudioContext && meetingAudioContext.state === "suspended") meetingAudioContext.resume();
    meetingAnalyser.getByteTimeDomainData(samples);
  }
  for (let index = 0; index < bars; index += 1) {
    let level = 0.035;
    if (playing) {
      const sample = samples[Math.floor((index / bars) * samples.length)] || 128;
      level = Math.min(1, Math.abs(sample - 128) / 42);
    }
    const barHeight = Math.max(2, level * height * 0.78);
    const x = gap + index * (barWidth + gap);
    const y = (height - barHeight) / 2;
    const place = index / bars;
    context.fillStyle = place < 0.34 ? "#d5dbe6" : place < 0.66 ? "#e0b15c" : "#f3d7a4";
    context.fillRect(x, y, barWidth, barHeight);
  }
  meetingVoiceFrame = requestAnimationFrame(paintMeetingVoice);
}

function startMeetingVoice() {
  cancelAnimationFrame(meetingVoiceFrame);
  meetingVoiceFrame = requestAnimationFrame(paintMeetingVoice);
}

function stopMeetingVoice() {
  cancelAnimationFrame(meetingVoiceFrame);
  meetingVoiceFrame = 0;
}

function setMeetingMenu(open) {
  const menu = document.querySelector("#call-meeting-menu");
  const button = document.querySelector("#call-meeting-button");
  if (!menu || !button) return;
  menu.hidden = !open;
  button.setAttribute("aria-expanded", open ? "true" : "false");
}

function openPortfolioMeeting() {
  const room = document.querySelector("#meeting-room");
  const speaker = document.querySelector("#meeting-speaker");
  if (!room) return;
  if (speaker) speaker.textContent = "Portfolio Manager";
  room.hidden = false;
  startMeetingVoice();
}

function closePortfolioMeeting() {
  const room = document.querySelector("#meeting-room");
  if (room) room.hidden = true;
  stopMeetingVoice();
}

document.querySelector("#call-meeting-button")?.addEventListener("click", () => {
  const menu = document.querySelector("#call-meeting-menu");
  setMeetingMenu(Boolean(menu && menu.hidden));
});

document.querySelector("#call-meeting-menu")?.addEventListener("click", (event) => {
  const choice = event.target.closest("[data-meeting]");
  if (!choice) return;
  setMeetingMenu(false);
  if (choice.dataset.meeting === "portfolio") openPortfolioMeeting();
});

document.querySelector("#meeting-close")?.addEventListener("click", closePortfolioMeeting);

document.addEventListener("click", (event) => {
  if (!event.target.closest("#call-meeting")) setMeetingMenu(false);
});

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  const room = document.querySelector("#meeting-room");
  if (room && !room.hidden) closePortfolioMeeting();
  setMeetingMenu(false);
});

document.querySelector("#gauge-read")?.addEventListener("click", () => {
  const detail = document.querySelector("#gauge-detail");
  const read = document.querySelector("#gauge-read");
  if (!detail || !read) return;
  const open = detail.hidden;
  detail.hidden = !open;
  read.setAttribute("aria-expanded", open ? "true" : "false");
});

loadGauge();
setInterval(loadGauge, 60000);

// ===== LIVE TRADES =====
// The trades the TradingView scripts place on the prop accounts, read from their alerts (owner, 2026-11-14).
// This page only shows them. Nothing here sends an order.
// Weekly blends (owner, 2026-11-16): its own workflow. The page reads the saved table; the desk measures and blends in the background.
const blendsState = { data: null, at: 0, busy: false, account: "50k", sort: { key: "rank", dir: "asc" } };
const BLEND_LOW_FIRST = new Set(["rank", "blend", "drawdown", "breaches", "days_to_target", "correlation"]);
// What a strategy is checked on by itself. The account's limits are the blend's, judged as one account.
const VERSION_WORDS = { both: "Both sides", short: "Shorts only", long: "Longs only", trend: "With the trend" };
const BLEND_CHECKS = {
  win: "80% won last week", trades: "3 trades last week", makes_money: "made money last week",
};

async function ensureBlends(force = false) {
  if (!blendsState.busy && (force || Date.now() - blendsState.at >= 15000)) {
    blendsState.busy = true;
    try {
      const response = await fetch("/api/weekly-blends");
      if (response.ok) {
        blendsState.data = await response.json();
        blendsState.at = Date.now();
      }
    } catch (error) {
      // The next refresh tries again.
    } finally {
      blendsState.busy = false;
    }
  }
  renderBlends();
}

function blendMembers(row) {
  return (row.members || []).map((member) => `<div><strong>${escapeHtml(member.size || "")}</strong> <a href="#" class="script-link" data-blend-script="${escapeHtml(member.key)}" title="View or copy the script">${escapeHtml(member.title)}</a>${member.role ? ` <em class="blend-role">${escapeHtml(member.role)}</em>` : ""} <small>${escapeHtml(member.root)} ${escapeHtml(member.timeframe)}${member.win == null ? "" : ` · won ${member.win}%`}${member.last_week ? ` · last week ${wholeDollars(member.last_week.profit)} on ${member.last_week.trades} ${member.last_week.trades === 1 ? "trade" : "trades"}` : ""} · ${escapeHtml(member.source || "")}</small></div>`).join("")
    + (row.mixed ? `<small>A size mix: the sizes above make every stretch money where one micro of each did not.</small>` : "");
}

function renderBlends() {
  const data = blendsState.data || {};
  const account = blendsState.account;
  const status = data.status || {};
  const select = document.querySelector("#blends-account");
  if (select && select.value !== account) select.value = account;
  let statusText = data.computed_at
    ? `The Blend researcher computed this ${data.computed_at} from ${data.measured || 0} of ${data.candidates || 0} candidates: ${(data.blends_tried || 0).toLocaleString("en-US")} blends tried, ${(data.kept_count || 0).toLocaleString("en-US")} made money in every ${data.period_weeks || 2}-week stretch at one micro each and ${(data.mixed_count || 0).toLocaleString("en-US")} more with another size mix (of ${(data.near_count || 0).toLocaleString("en-US")} near misses tried); the ${data.sized || 0} most consistent were sized for the accounts. It looks again every two hours.`
    : "The first run has not finished yet.";
  if (status.running) {
    statusText += status.step === "measuring"
      ? ` Measuring ${status.done || 0} of ${status.total || 0}${status.current ? `: ${status.current}` : ""}. The table fills in as it goes.`
      : " Blending now.";
  }
  if (data.unmeasured) statusText += ` ${data.unmeasured} candidates are not measured yet.`;
  if (data.deleted) statusText += ` ${data.deleted} deleted blends are hidden.`;
  document.querySelector("#blends-status").textContent = statusText;
  document.querySelector("#blends-refresh").disabled = Boolean(status.running);
  const summary = (data.summary || {})[account] || {};
  const rule = (data.rules || {})[account] || {};
  const rows = ((data.accounts || {})[account] || []).map((row, index) => ({ ...row, _rank: index + 1 }));
  // The drawdown the owner set for this account (2026-11-28); the table shows the last run's until it blends again.
  const setDrawdown = data.settings?.drawdown?.[account];
  const drawdownInput = document.querySelector("#blends-drawdown");
  if (drawdownInput && setDrawdown != null && document.activeElement !== drawdownInput && drawdownInput.dataset.account !== account + setDrawdown) {
    drawdownInput.value = setDrawdown;
    drawdownInput.dataset.account = account + setDrawdown;
  }
  const drawdownNote = document.querySelector("#blends-drawdown-note");
  if (drawdownNote && !drawdownNote.dataset.fresh) {
    drawdownNote.textContent = setDrawdown != null && rule.drawdown != null && Number(setDrawdown) !== Number(rule.drawdown)
      ? `The table below was blended at ${wholeDollars(rule.drawdown)}. ${wholeDollars(setDrawdown)} is used from the next run.`
      : "";
  }
  sortBy(rows, blendsState.sort, (row, key) => key === "rank" ? row._rank
    : key === "blend" ? (row.members || []).map((m) => m.title).join(" + ") : row[key]);
  markSorted("#blends-table", blendsState.sort);
  const limits = rule.trail ? ` Limits on this account: drawdown ${wholeDollars(rule.drawdown)}, trail ${wholeDollars(rule.trail)}, ${rule.worst_day != null ? `worst day ${wholeDollars(rule.worst_day)}, ` : ""}${rule.max_contracts ? `at most ${rule.max_contracts} contracts (a micro counts a tenth)` : "contracts within the account maximum"}.` : "";
  const picked = data.versions_picked || {};
  const head = `${data.in_week ?? 0} of ${data.measured ?? 0} strategies are in for the week: they won ${data.win_line ?? 80}% or more of at least ${data.min_last_week_trades ?? 3} trades last week (${picked.both ?? 0} both sides, ${picked.short ?? 0} shorts only, ${picked.long ?? 0} longs only, ${picked.trend ?? 0} with the trend).`;
  document.querySelector("#blends-summary").textContent = rows.length
    ? `${head} ${summary.blends || rows.length} blends of them fit this account, ranked by last week's win rate, then last week's profit; ${summary.without_breach || 0} never breached the trail on any start day last week.${limits}`
    : `${head} No blend of them fits this account yet.${limits}`;
  const floor = data.min_per_week || 3000;
  if (summary.below_per_week && !rows.length) document.querySelector("#blends-summary").textContent = `${head} No blend made ${wholeDollars(floor)} last week on this account.${limits}`;
  if (summary.quiet_last_week) document.querySelector("#blends-summary").textContent += ` ${summary.quiet_last_week} blends were left out for having no trade day in the last week.`;
  if (summary.below_per_week) document.querySelector("#blends-summary").textContent += ` ${summary.below_per_week} blends were left out for making under ${wholeDollars(floor)} last week; the best of them made ${wholeDollars(summary.best_below_per_week)}.`;
  document.querySelector("#blends-table tbody").innerHTML = rows.map((row) => `
    <tr class="${row.breaches ? "blend-breached" : ""}">
      <td>${row._rank}</td>
      <td>${blendMembers(row)}<small>${row.contracts} ${Number(row.contracts) === 1 ? "contract" : "contracts"} (a micro counts a tenth) · ${escapeHtml(row.from || "")} to ${escapeHtml(row.through || "")}</small></td>
      <td><strong>${row.last_week_win == null ? "—" : `${row.last_week_win}%`}</strong> <small>${row.last_week_trades ?? 0} trades on ${row.last_week_days ?? 0} ${row.last_week_days === 1 ? "day" : "days"}</small></td>
      <td><strong>${row.last_week == null ? "—" : wholeDollars(row.last_week)}</strong></td>
      <td>${row.win2 == null ? "—" : `${row.win2}%`} <small>${row.trades2 ?? 0} trades, ${wholeDollars(row.profit2)}</small></td>
      <td>${row.win4 == null ? "—" : `${row.win4}%`} <small>${row.trades4 ?? 0} trades, ${wholeDollars(row.profit4)}</small></td>
      <td>${row.expectancy == null ? "—" : money(row.expectancy)}${row.expectancy_r == null ? "" : ` <small>${rMultiple(row.expectancy_r)}</small>`}</td>
      <td>${row.at_risk == null ? "—" : wholeDollars(row.at_risk)} <small>if every strategy is stopped once</small></td>
      <td>${wholeDollars(row.worst_day)}</td>
      <td>${wholeDollars(row.drawdown)}</td>
      <td>${row.breaches} of ${row.starts}${row.first_breach ? ` <small>first ${escapeHtml(row.first_breach)}</small>` : ""}</td>
      <td>${row.days_to_target == null ? "—" : `${row.days_to_target} days <small>${row.target_starts} of ${row.starts} starts</small>`}</td>
      <td>${row.correlation == null ? "—" : row.correlation}</td>
      <td><button type="button" class="ghost" data-blend-delete="${escapeHtml(row.key)}">Delete</button></td>
    </tr>`).join("");
  const hind = data.hindsight;
  const closest = data.closest || [];
  document.querySelector("#blends-hindsight").textContent = false && hind && hind.after
    ? `Hindsight test at one micro each: picked on the first half of its weeks, ${(hind.members || []).map((m) => `${m.title} ${m.root} ${m.timeframe}`).join(" + ")} averaged ${wholeDollars(hind.first_average_per_strategy)} a week for each strategy. On the second half it was up ${hind.after.weeks_up} of ${hind.after.weeks} weeks and averaged ${wholeDollars(hind.after.average_per_strategy)}, worst week ${wholeDollars(hind.after.worst_week)}. Expect running it to look more like the second half.`
    : closest.length
      ? `No blend made money in every ${data.period_weeks || 2}-week stretch yet. Nearest: ${closest.slice(0, 3).map((item) => `${item.members.map((m) => `${m.title} ${m.root}`).join(" + ")} (${item.losing_periods ?? item.losing_weeks} losing stretches)`).join("; ")}.`
      : "";
  document.querySelector("#blends-guidelines").innerHTML = (data.guidelines || []).map((line) => `<li>${escapeHtml(line)}</li>`).join("");
  document.querySelector("#blends-strategies tbody").innerHTML = (data.strategies || []).map((row) => {
    // Only the checks on a strategy by itself, from this table or one saved before the account limits moved to the blend.
    const checks = row.checks || ((row.accounts || {})[account] || {}).checks || {};
    const judged = Object.keys(BLEND_CHECKS).filter((name) => name in checks);
    const passed = judged.filter((name) => checks[name] === true).length;
    const inBlends = (row.in_blends || {})[account];
    const missed = judged.filter((name) => checks[name] === false).map((name) => BLEND_CHECKS[name]);
    return `<tr>
      <td><a href="#" class="script-link" data-blend-script="${escapeHtml(row.key)}" title="View or copy the script">${escapeHtml(row.title)}</a></td>
      <td>${escapeHtml(row.root)} ${escapeHtml(row.timeframe)}</td>
      <td><small>${escapeHtml(row.source || "")}</small></td>
      <td>${escapeHtml(VERSION_WORDS[row.version] || "Both sides")}</td>
      <td><strong>${row.win1 == null ? "—" : `${row.win1}%`}</strong> <small>${row.trades1 ?? 0} trades</small></td>
      <td>${row.last_week == null ? "—" : wholeDollars(row.last_week)}</td>
      <td><small>${Object.entries(row.versions || {}).map(([name, v]) => `${escapeHtml(VERSION_WORDS[name] || name)}: ${v.win == null ? "no trades" : `${v.win}% of ${v.trades}`}`).join(" · ")}</small></td>
      <td>${row.win2 == null ? "—" : `${row.win2}%`} <small>${row.trades2 ?? 0} trades</small></td>
      <td>${row.win4 == null ? "—" : `${row.win4}%`} <small>${row.trades4 ?? 0} trades</small></td>
      <td>${row.average_win == null ? "—" : money(row.average_win)}</td>
      <td>${row.average_loss == null ? "—" : money(row.average_loss)}</td>
      <td>${libraryExpectancy(row) == null ? "—" : money(libraryExpectancy(row))} <small>${row.win_rate == null ? "" : `${row.win_rate}% of ${row.trades ?? 0}`}</small></td>
      <td>${row.worst_day == null ? "—" : wholeDollars(row.worst_day)}</td>
      <td>${inBlends == null ? "—" : inBlends}</td>
      <td>${row.in_week ? "<strong>In</strong>" : "Not this week"}${missed.length ? ` <small>missed: ${escapeHtml(missed.join(", "))}</small>` : ""}</td>
    </tr>`;
  }).join("");
  const left = [];
  if ((data.losing || []).length) left.push(`${data.losing.length} lost money at their smallest size and are left out`);
  if ((data.failed || []).length) left.push(`${data.failed.length} could not be rerun (tried again after a day)`);
  document.querySelector("#blends-left-out").textContent = left.length ? `${left.join("; ")}.` : "";
}

document.querySelector("#blends-table thead").addEventListener("click", (event) => {
  const th = event.target.closest("th[data-sort]");
  if (!th) return;
  const key = th.dataset.sort;
  if (blendsState.sort.key === key) blendsState.sort.dir = blendsState.sort.dir === "asc" ? "desc" : "asc";
  else blendsState.sort = { key, dir: BLEND_LOW_FIRST.has(key) ? "asc" : "desc" };
  renderBlends();
});

document.querySelector("#blends-drawdown-form")?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const account = blendsState.account;
  const input = document.querySelector("#blends-drawdown");
  const note = document.querySelector("#blends-drawdown-note");
  note.dataset.fresh = "1";
  note.textContent = "Saving…";
  try {
    const response = await fetch("/api/weekly-blends/settings", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ drawdown: { [account]: Number(input.value) } }),
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      note.textContent = typeof body.detail === "string" ? body.detail : "Not saved.";
      return;
    }
    blendsState.data = body;
    blendsState.at = Date.now();
    note.textContent = `Saved: ${wholeDollars(body.settings?.drawdown?.[account])} on the ${account}. Used from the next run; press "Measure and blend again" to blend now.`;
    renderBlends();
  } catch (error) {
    note.textContent = "Not saved: the desk did not answer.";
  } finally {
    setTimeout(() => { delete note.dataset.fresh; }, 15000);
  }
});

document.querySelector("#blends-account").addEventListener("change", (event) => {
  blendsState.account = event.target.value;
  renderBlends();
});

document.querySelector("#blends-refresh").addEventListener("click", async () => {
  await fetch("/api/weekly-blends/refresh", { method: "POST" });
  ensureBlends(true);
});

document.querySelector("#blends-table").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-blend-delete]");
  if (!button) return;
  if (!window.confirm("Delete this blend from the table? Its strategies stay in contention.")) return;
  const response = await fetch("/api/weekly-blends/delete", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ key: button.dataset.blendDelete }),
  });
  if (response.ok) {
    blendsState.data = await response.json();
    blendsState.at = Date.now();
    renderBlends();
  }
});

// Evaluation blends (owner, 2026-11-16): +$6,000 within 30 days on a 100k evaluation. The Evaluation researcher saves the table.
const evalsState = { data: null, at: 0, busy: false, trail: "3500", sort: { key: "rank", dir: "asc" } };

// Columns where a smaller number is better sort smallest first on the first click.
const EVALS_LOW_FIRST = new Set(["rank", "blend", "days_typical", "breach_share", "out_of_time", "drawdown"]);

function evalsSortValue(row, key) {
  if (key === "rank") return row._rank;
  if (key === "blend") return (row.members || []).map((member) => `${member.title} ${member.root} ${member.timeframe}`).join(" + ");
  return row[key];
}

// Sorts in place. A blank cell goes last either way; equal cells keep the researcher's order.
function sortEvalRows(rows, { key, dir }) {
  rows.sort((left, right) => {
    const a = evalsSortValue(left, key);
    const b = evalsSortValue(right, key);
    let cmp;
    if (key === "blend") {
      cmp = String(a ?? "").localeCompare(String(b ?? ""));
    } else {
      const missingA = a == null || !Number.isFinite(Number(a));
      const missingB = b == null || !Number.isFinite(Number(b));
      if (missingA || missingB) return (missingA - missingB) || left._rank - right._rank;
      cmp = Number(a) - Number(b);
    }
    return (dir === "asc" ? cmp : -cmp) || left._rank - right._rank;
  });
}

async function ensureEvals(force = false) {
  if (!evalsState.busy && (force || Date.now() - evalsState.at >= 15000)) {
    evalsState.busy = true;
    try {
      const response = await fetch("/api/eval-blends");
      if (response.ok) {
        evalsState.data = await response.json();
        evalsState.at = Date.now();
      }
    } catch (error) {
      // The next refresh tries again.
    } finally {
      evalsState.busy = false;
    }
  }
  renderEvals();
}

function renderEvals() {
  const data = evalsState.data || {};
  const trail = evalsState.trail;
  const status = data.status || {};
  const target = wholeDollars(data.target || 6000);
  const days = data.days || 30;
  let statusText = data.computed_at
    ? `The Evaluation researcher computed this ${data.computed_at}: ${(data.tried || 0).toLocaleString("en-US")} blends of 1 to 4 instruments screened from ${data.measured || 0} profitable backtested strategies, the best ${data.sized || 0} sized for each trail, at most ${data.max_contracts || 6} contracts (a micro counts a tenth). It looks again every two hours.`
    : "The first run has not finished yet. It starts ten minutes after the desk does.";
  if (status.running) statusText += " Screening and sizing now.";
  document.querySelector("#evals-status").textContent = statusText;
  document.querySelector("#evals-refresh").disabled = Boolean(status.running);
  const rows = ((data.trails || {})[trail] || []).map((row, index) => ({ ...row, _rank: index + 1 }));
  sortEvalRows(rows, evalsState.sort);
  document.querySelectorAll("#evals-table th[data-sort]").forEach((th) => {
    const on = th.dataset.sort === evalsState.sort.key;
    th.classList.toggle("sorted", on);
    th.dataset.dir = on ? evalsState.sort.dir : "";
    th.setAttribute("aria-sort", on ? (evalsState.sort.dir === "asc" ? "ascending" : "descending") : "none");
  });
  const summary = (data.summary || {})[trail] || {};
  document.querySelector("#evals-summary").textContent = rows.length
    ? `On a ${wholeDollars(Number(trail))} trail: ${summary.any_pass || 0} blends reached ${target} within ${days} days from at least one start day, ${summary.half_pass || 0} from half the start days or more. ${evalsState.sort.key === "rank" ? "The most start days passed come first, then the fewest breached, then the fewest days." : "Sorted by the column you chose; # is still the researcher's rank. Click # to put it back."}`
    : "No blend sized for this trail yet.";
  document.querySelector("#evals-table tbody").innerHTML = rows.map((row) => `
    <tr class="${row.pass_share < 50 ? "blend-breached" : ""}">
      <td>${row._rank}</td>
      <td>${blendMembers(row)}<small>${row.contracts} ${Number(row.contracts) === 1 ? "contract" : "contracts"} (a micro counts a tenth) · ${escapeHtml(row.from || "")} to ${escapeHtml(row.through || "")}</small></td>
      <td><strong>${row.pass_share}%</strong> <small>${row.passed} of ${row.starts}</small></td>
      <td>${row.days_typical == null ? "—" : `${row.days_typical} days <small>typical · fastest ${row.days_fastest === 0 ? "the same day" : `${row.days_fastest} days`}</small>`}</td>
      <td>${row.breach_share}% <small>${row.breached}</small></td>
      <td>${row.out_of_time}</td>
      <td><strong>${wholeDollars(row.profit)}</strong></td>
      <td>${wholeDollars(row.average_month)}</td>
      <td>${wholeDollars(row.drawdown)}</td>
      <td>${wholeDollars(row.worst_day)}</td>
      <td>${row.expectancy == null ? "—" : money(row.expectancy)} <small>${row.trades ? `a trade over ${row.trades}` : ""}</small></td>
    </tr>`).join("");
  document.querySelector("#evals-guidelines").innerHTML = (data.guidelines || []).map((line) => `<li>${escapeHtml(line)}</li>`).join("");
}

document.querySelector("#evals-table thead").addEventListener("click", (event) => {
  const th = event.target.closest("th[data-sort]");
  if (!th) return;
  const key = th.dataset.sort;
  if (evalsState.sort.key === key) evalsState.sort.dir = evalsState.sort.dir === "asc" ? "desc" : "asc";
  else evalsState.sort = { key, dir: EVALS_LOW_FIRST.has(key) ? "asc" : "desc" };
  renderEvals();
});

document.querySelector("#evals-trail").addEventListener("change", (event) => {
  evalsState.trail = event.target.value;
  renderEvals();
});

document.querySelector("#evals-refresh").addEventListener("click", async () => {
  await fetch("/api/eval-blends/refresh", { method: "POST" });
  ensureEvals(true);
});

// Long vs short and Trend blends (owner, 2026-11-19): one table from the Trend researcher, two pages.
const trendState = {
  data: null, at: 0, busy: false, saving: false,
  sort: { key: "rank", dir: "asc" },
  sidesSort: { key: "4.short", dir: "desc" },
  blendSort: { key: "4.short", dir: "desc" },
};
const TREND_LOW_FIRST = new Set(["rank", "blend", "trend", "drawdown", "title", "names", "lately"]);
const SIDE_WINDOWS = [["2", "2 weeks"], ["4", "4 weeks"], ["8", "8 weeks"], ["year", "Year"]];

async function ensureTrends(force = false) {
  if (!trendState.busy && (force || Date.now() - trendState.at >= 15000)) {
    trendState.busy = true;
    try {
      const response = await fetch("/api/trend-blends");
      if (response.ok) {
        trendState.data = await response.json();
        trendState.at = Date.now();
      }
    } catch (error) {
      // The next refresh tries again.
    } finally {
      trendState.busy = false;
    }
  }
  if (state.channel === "sides") renderSides();
  if (state.channel === "trends") renderTrends();
}

function trendStatusText(data) {
  const status = data.status || {};
  let text = data.computed_at
    ? `The Trend researcher computed this ${data.computed_at} from ${data.measured || 0} of ${data.candidates || 0} profitable backtested strategies rerun on their latest bars (newest bar ${data.newest || "—"}).`
    : "The first run has not finished yet. It starts fifteen minutes after the desk does, and the first reruns take a few hours.";
  if (data.unmeasured) text += ` ${data.unmeasured} still to rerun.`;
  if (status.running) {
    text += status.step === "rerunning"
      ? ` Rerunning now: ${status.done || 0} of ${status.total || 0}${status.current ? ` (${status.current})` : ""}.`
      : " Reading the trend and blending now.";
  }
  return text;
}

// The value a column sorts by: "4.short" is the short side's profit over 4 weeks.
function sideValue(row, key) {
  if (key === "title") return `${row.title} ${row.root} ${row.timeframe}`;
  if (key === "names" || key === "lately") return row[key];
  const [weeks, side] = key.split(".");
  return row.windows?.[weeks]?.[side]?.[0];
}

function sortBy(rows, { key, dir }, valueOf) {
  rows.sort((left, right) => {
    const a = valueOf(left, key);
    const b = valueOf(right, key);
    let cmp;
    if (typeof a === "string" || typeof b === "string") {
      cmp = String(a ?? "").localeCompare(String(b ?? ""));
    } else {
      const missingA = a == null || !Number.isFinite(Number(a));
      const missingB = b == null || !Number.isFinite(Number(b));
      if (missingA || missingB) return missingA - missingB;
      cmp = Number(a) - Number(b);
    }
    return dir === "asc" ? cmp : -cmp;
  });
}

function markSorted(table, sort) {
  document.querySelectorAll(`${table} th[data-sort]`).forEach((th) => {
    const on = th.dataset.sort === sort.key;
    th.classList.toggle("sorted", on);
    th.dataset.dir = on ? sort.dir : "";
    th.setAttribute("aria-sort", on ? (sort.dir === "asc" ? "ascending" : "descending") : "none");
  });
}

function sideCells(windows) {
  return SIDE_WINDOWS.map(([weeks]) => ["long", "short"].map((side) => {
    const [profit, count] = windows?.[weeks]?.[side] || [0, 0];
    return `<td class="${count ? pnlClass(profit) : ""}">${count ? wholeDollars(profit) : "—"} <small>${count} ${count === 1 ? "trade" : "trades"}</small></td>`;
  }).join("")).join("");
}

function renderSides() {
  const data = trendState.data || {};
  document.querySelector("#sides-status").textContent = trendStatusText(data);
  document.querySelector("#sides-refresh").disabled = Boolean(data.status?.running);
  const rootSelect = document.querySelector("#sides-root");
  const roots = [...new Set((data.strategies || []).map((row) => row.root))].sort();
  const chosenRoot = rootSelect.value;
  const options = `<option value="">All</option>${roots.map((root) => `<option value="${escapeHtml(root)}">${escapeHtml(root)}</option>`).join("")}`;
  if (rootSelect.dataset.options !== options) {
    rootSelect.innerHTML = options;
    rootSelect.dataset.options = options;
    rootSelect.value = roots.includes(chosenRoot) ? chosenRoot : "";
  }
  const lately = document.querySelector("#sides-lately").value;
  const query = document.querySelector("#sides-search").value.trim().toLowerCase();
  const rows = (data.strategies || []).filter((row) => (!rootSelect.value || row.root === rootSelect.value)
    && (!lately || row.lately === lately) && (!query || row.title.toLowerCase().includes(query)));
  sortBy(rows, trendState.sidesSort, sideValue);
  markSorted("#sides-table", trendState.sidesSort);
  document.querySelector("#sides-table tbody").innerHTML = rows.length ? rows.map((row) => `
    <tr>
      <td><a href="#" class="script-link" data-blend-script="${escapeHtml(row.key)}" title="View or copy the script">${escapeHtml(row.title)}</a><small>${escapeHtml(row.root)} ${escapeHtml(row.timeframe)} · ${escapeHtml(row.source || "")} · through ${escapeHtml(row.through || "")}</small></td>
      <td>${escapeHtml(row.lately || "")}</td>
      ${sideCells(row.windows)}
    </tr>`).join("") : `<tr><td colspan="10">No strategy has been rerun with its sides yet.</td></tr>`;
  const blends = (data.blend_splits || []).map((row) => ({ ...row, lately: sidesLately(row.windows) }));
  sortBy(blends, trendState.blendSort, sideValue);
  markSorted("#sides-blends", trendState.blendSort);
  document.querySelector("#sides-blends tbody").innerHTML = blends.length ? blends.map((row) => `
    <tr>
      <td>${blendMembers(row)}<small>${escapeHtml(row.source)} #${row.rank}${row.missing?.length ? ` · not rerun yet: ${escapeHtml(row.missing.join(", "))}` : ""}</small></td>
      <td>${escapeHtml(row.lately)}</td>
      ${sideCells(row.windows)}
    </tr>`).join("") : `<tr><td colspan="10">No blend's members have been rerun with their sides yet.</td></tr>`;
}

function sidesLately(windows) {
  const four = windows?.["4"] || {};
  const [longProfit, longCount] = four.long || [0, 0];
  const [shortProfit, shortCount] = four.short || [0, 0];
  if (!longCount && !shortCount) return "No trades";
  if (shortProfit > 0 && longProfit <= 0) return "Shorts carry it";
  if (longProfit > 0 && shortProfit <= 0) return "Longs carry it";
  if (longProfit > 0 && shortProfit > 0) return "Both made money";
  return "Both lost";
}

function trendWord(state) {
  if (state === 1) return `<span class="trend-up">▲ Up</span>`;
  if (state === -1) return `<span class="trend-down">▼ Down</span>`;
  if (state === 0) return `<span class="trend-range">◆ Ranging</span>`;
  return "—";
}

function trendValue(row, key) {
  if (key === "rank") return row._rank;
  if (key === "blend") return (row.members || []).map((m) => `${m.title} ${m.root} ${m.timeframe}`).join(" + ");
  return row[key];
}

function fillTrendControls(data) {
  const choices = data.choices || {};
  const saved = data.saved_settings || {};
  const indicator = document.querySelector("#trends-indicator");
  const options = `<option value="best">Best for this desk</option>${Object.entries(choices.indicators || {}).map(([key, label]) => `<option value="${escapeHtml(key)}">${escapeHtml(label)}</option>`).join("")}`;
  if (indicator.dataset.options !== options) {
    indicator.innerHTML = options;
    indicator.dataset.options = options;
  }
  if (trendState.saving || document.activeElement?.closest?.("#trends .library-tools")) return;
  indicator.value = saved.indicator || "best";
  document.querySelector("#trends-timeframe").value = saved.timeframe || "best";
  document.querySelector("#trends-length").value = saved.length || "";
  document.querySelector("#trends-sides").value = saved.sides || "trend";
  const used = data.used || {};
  document.querySelector("#trends-length").placeholder = used.indicator ? `${choices.default_lengths?.[used.indicator] ?? "default"} (default)` : "default";
}

function paceText(pace) {
  if (!pace) return "—";
  return ["8", "4", "2"].map((weeks) => {
    const value = pace[weeks];
    return value == null ? "—" : `<span class="${pnlClass(value)}">${wholeDollars(value)}</span>`;
  }).join(" → ");
}

const OVERRIDE_WORDS = { auto: "Auto (the indicator)", down: "Down: shorts only", up: "Up: longs only", range: "Ranging: both" };

// What one strategy in a blend risks and did over the 8 weeks (owner, 2026-11-19).
function memberStats(m) {
  if (m.trades == null) return "";
  const now = m.risk_now ?? m.risk;
  const risk = now == null ? "no dollar stop" : `risks ${wholeDollars(now)} a trade at ${m.pick === "full" ? "full size" : "the micro"}`;
  const other = m.pick === "full" ? m.risk : m.full_risk;
  const fullRisk = other != null && other !== now ? ` (${wholeDollars(other)} at ${m.pick === "full" ? "the micro" : "full size"})` : "";
  return `<small class="member-stats">${risk}${fullRisk} · worst trade ${wholeDollars(m.worst_trade)} · worst open ${wholeDollars(m.worst_open)} · 8 weeks ${wholeDollars(m.profit)}, drawdown ${wholeDollars(m.drawdown)}, worst day ${wholeDollars(m.worst_day)}, won ${m.win == null ? "—" : `${m.win}%`} of ${m.trades}${m.full_profit !== m.profit ? ` · full size ${wholeDollars(m.full_profit)}, drawdown ${wholeDollars(m.full_drawdown)}, worst trade ${wholeDollars(m.full_worst_trade)}` : ""}</small>`;
}

function accountLine(row) {
  const check = row.accounts || {};
  const parts = Object.entries(check).map(([name, c]) => `${name} ($${Number(c.trail).toLocaleString("en-US")} trail): ${c.fits ? "fits" : "would breach"}, uses ${c.share}%`);
  const worth = row.r != null ? ` ${row.r}R a trade over the 8 weeks.` : "";
  return parts.length ? `<small class="account-line"><strong>At these sizes:</strong> drawdown ${wholeDollars(row.dd8)} plus worst moment open together ${wholeDollars(row.worst_open_together)}. ${parts.join(" · ")}.${worth}</small>` : "";
}

function windowCell(row, weeks) {
  const sides = row.sides?.[weeks] || {};
  const [longProfit, longCount] = sides.long || [0, 0];
  const [shortProfit, shortCount] = sides.short || [0, 0];
  const [won, count] = row.wins?.[weeks] || [0, 0];
  const rate = row[`win${weeks}`];
  const sideText = longCount && shortCount
    ? `long ${wholeDollars(longProfit)} (${longCount}) · short ${wholeDollars(shortProfit)} (${shortCount})`
    : shortCount ? `shorts only (${shortCount})` : longCount ? `longs only (${longCount})` : "no trades";
  return `<td class="${pnlClass(row[`p${weeks}`])}"><strong>${wholeDollars(row[`p${weeks}`])}</strong><small>won ${rate == null ? "—" : `${rate}%`} (${won} of ${count})</small><small>drawdown ${row[`dd${weeks}`] == null ? "—" : wholeDollars(row[`dd${weeks}`])}</small><small>all micro ${wholeDollars(row[`micro${weeks}`])} · all full size ${wholeDollars(row[`full${weeks}`])}</small><small>${sideText}</small></td>`;
}

function renderTrends() {
  const data = trendState.data || {};
  document.querySelector("#trends-status").textContent = trendStatusText(data);
  document.querySelector("#trends-refresh").disabled = Boolean(data.status?.running);
  fillTrendControls(data);
  const used = data.used || {};
  const score = used.score;
  document.querySelector("#trends-used").textContent = used.indicator
    ? `The indicator in use: ${used.label} ${used.length} on the ${used.timeframe} chart${used.auto ? " (Best: chosen from the scores below)" : ""}.${score ? ` Over the year it would have skipped ${score.skipped_share}% of the desk's trades and changed their profit by ${wholeDollars(score.change)} (first half ${wholeDollars(score.first_half)}, second half ${wholeDollars(score.second_half)}).` : ""} An instrument you set by hand uses your setting instead.`
    : "";
  const overrideChoices = data.choices?.overrides || ["auto", "down", "up", "range"];
  if (!document.activeElement?.closest?.("#trends-markets")) {
    document.querySelector("#trends-markets tbody").innerHTML = (data.markets || []).map((row) => `
      <tr>
        <td><strong>${escapeHtml(row.root)}</strong> <small>${escapeHtml(row.market || "")}</small></td>
        <td>${trendWord(row.state)}</td>
        <td><select class="trend-override" data-root="${escapeHtml(row.root)}">${overrideChoices.map((value) => `<option value="${value}" ${value === (row.override || "auto") ? "selected" : ""}>${OVERRIDE_WORDS[value] || value}</option>`).join("")}</select></td>
        <td>${escapeHtml(row.since || "—")}</td>
        <td>${escapeHtml(row.note || "")}</td>
        <td>${paceText(row.pace?.short)}</td>
        <td>${paceText(row.pace?.long)}</td>
        <td>${escapeHtml(row.confirms || "")}${row.strategies ? ` <small>${row.strategies} strategies</small>` : ""}</td>
        <td>${escapeHtml(row.data_through || "—")}${row.fresh === false ? " <small>behind: left out of the trend blends</small>" : ""}</td>
      </tr>`).join("") || `<tr><td colspan="9">The trend has not been read yet.</td></tr>`;
  }
  const scores = data.scores || [];
  const best = scores[0];
  document.querySelector("#trends-scores-note").textContent = best
    ? `Each setting is tried on every strategy's year: a trade against the trend is skipped and the rest are kept. The best setting helps in both halves of the year, not just one: here that is ${best.label} on the ${best.timeframe} chart${best.helps_both_halves ? "" : ". No setting helped in both halves: skipping the trades against the trend cost these strategies money over the year, so lean on the recent pattern and your own setting"}. A setting that never says ranging (Supertrend) skips more trades; one that says ranging often keeps more of them.`
    : "Scored once strategies have been rerun with their sides.";
  document.querySelector("#trends-scores tbody").innerHTML = scores.map((row) => `
    <tr class="${row.indicator === used.indicator && row.timeframe === used.timeframe ? "trend-in-use" : ""}">
      <td>${row.rank}</td>
      <td>${escapeHtml(row.label)} ${row.length}</td>
      <td>${escapeHtml(row.timeframe)}</td>
      <td>${row.skipped_share}% <small>${row.skipped.toLocaleString("en-US")} of ${row.trades.toLocaleString("en-US")}</small></td>
      <td class="${pnlClass(row.change)}">${wholeDollars(row.change)}</td>
      <td class="${pnlClass(row.first_half)}">${wholeDollars(row.first_half)}</td>
      <td class="${pnlClass(row.second_half)}">${wholeDollars(row.second_half)}</td>
      <td>${row.with_trend_avg == null ? "—" : money(row.with_trend_avg)}</td>
      <td>${row.against_avg == null ? "—" : money(row.against_avg)}</td>
      <td>${row.ranging_share}%</td>
    </tr>`).join("");
  const rows = (data.rows || []).map((row, index) => ({ ...row, _rank: index + 1 }));
  sortBy(rows, trendState.sort, trendValue);
  markSorted("#trends-table", trendState.sort);
  const counts = { Short: 0, Long: 0, Mixed: 0 };
  let rising = 0;
  rows.forEach((row) => { counts[row.trend] = (counts[row.trend] || 0) + 1; rising += row.improving ? 1 : 0; });
  document.querySelector("#trends-summary").textContent = rows.length
    ? `The top ${rows.length} blends by the last 4 weeks' profit times their win rate squared, all-trend-side blends first, that made money over the last 8, 4 and 2 weeks and lost money in none of the last 4 weeks to ${data.recent_through}: ${counts.Short} short, ${counts.Long} long, ${counts.Mixed} mixed; ${rising} with a rising weekly pace. ${(data.tried || 0).toLocaleString("en-US")} blends tried from the best ${data.pool || 0} strategies.${data.dropped_for_trail ? ` ${data.dropped_for_trail} blends were dropped because they would breach both trails even on micros.` : ""}${data.quiet_last_week ? ` ${data.quiet_last_week} had fewer than 5 trades in the last 7 days.` : ""}${data.losing_week ? ` ${data.losing_week} lost money in one of the last 4 weeks.` : ""}${data.left_out?.length ? ` Left out, data behind: ${data.left_out.join(", ")}.` : ""}${Object.keys(data.data_holes || {}).length ? ` Alert candles are missing from the last week on ${Object.keys(data.data_holes).join(", ")} (${escapeHtml([...new Set(Object.values(data.data_holes).flat())].slice(0, 3).join("; "))}), so last week's trades are short and blends can fall under 5 trades until a full week has arrived.` : ""}`
    : (data.computed_at ? "No blend made money over each of the last 8, 4 and 2 weeks with the trend rule yet." : "");
  document.querySelector("#trends-table tbody").innerHTML = rows.map((row) => row.owner && !(row.members || []).length ? `
    <tr class="trend-owner">
      <td>${row._rank}</td>
      <td colspan="12"><strong>Your set: ${escapeHtml(row.owner)}</strong> <small>Waiting for the Trend researcher to run ${escapeHtml((row.waiting || []).join(", "))}.</small></td>
    </tr>` : `
    <tr class="${row.owner ? "trend-owner" : ""}">
      <td>${row._rank}</td>
      <td>${(row.members || []).map((m) => `<div><strong>${escapeHtml(m.size || "")}</strong> <a href="#" class="script-link" data-blend-script="${escapeHtml(m.key)}" data-blend-side="${m.copy_side != null ? m.copy_side : m.type === "Short" ? "short" : m.type === "Long" ? "long" : ""}" title="${m.copy_side === "trend" ? "View or copy the script, with the desk side switch set to With the trend" : "View or copy the script, on its trend's side only"}">${escapeHtml(m.title)}</a> <em class="blend-role">${escapeHtml(m.type)}</em> <small>${escapeHtml(m.root)} ${escapeHtml(m.timeframe)} · trend ${escapeHtml(m.trend)} · ${escapeHtml(m.source || "")}</small>${memberStats(m)}</div>`).join("")}${accountLine(row)}</td>
      <td><strong>${escapeHtml(row.trend)}</strong>${row.owner ? `<small>Your set: ${escapeHtml(row.owner)}${ownerChecks(row)}</small>` : ""}</td>
      ${windowCell(row, "8")}
      ${windowCell(row, "4")}
      ${windowCell(row, "2")}
      ${windowCell(row, "1")}
      <td><strong>${row.win4 == null ? "—" : `${row.win4}%`}</strong><small>over 4 weeks · 8 weeks ${row.win8 ?? "—"}% · 2 weeks ${row.win2 ?? "—"}% · 1 week ${row.win1 ?? "—"}%</small>${weekByWeek(row.weeks)}</td>
      <td>${paceText({ 8: row.pace8, 4: row.pace4, 2: row.pace2 })}<small>${row.improving ? "rising: confirms the trend" : "not rising"}</small></td>
      <td>${wholeDollars(row.drawdown)} <small>worst day ${wholeDollars(row.worst_day)}</small></td>
      <td>${row.days_up == null ? "—" : `${row.days_up}%`}</td>
      <td class="${pnlClass(row.since_profit)}">${wholeDollars(row.since_profit)}<small>won ${row.since_win == null ? "—" : `${row.since_win}%`} of ${row.since_trades} · drawdown ${wholeDollars(row.since_drawdown)}</small><small>since ${escapeHtml(row.since || "—")}</small></td>
      <td>${row.recent_trades}${row.trades_a_day == null ? "" : `<small>${row.trades_a_day} a day over 4 weeks</small>`}</td>
      <td>${row.expectancy == null ? "—" : money(row.expectancy)}</td>
    </tr>`).join("");
  document.querySelector("#trends-guidelines").innerHTML = (data.guidelines || []).map((line) => `<li>${escapeHtml(line)}</li>`).join("");
}

function ownerChecks(row) {
  const checks = row.checks || {};
  const notes = [];
  if (checks.no_losing_week === false) notes.push("lost money in one of the last 4 weeks");
  if (checks.traded_last_week === false) notes.push("no trade in the last week");
  if (checks.fits_a_trail === false) notes.push("would breach both trails at full size");
  if (row.waiting?.length) notes.push(`still running ${row.waiting.join(", ")}`);
  return notes.length ? ` · ${escapeHtml(notes.join("; "))}` : "";
}

function weekByWeek(weeks) {
  if (!weeks?.length) return "";
  return `<small>Week by week at full size, newest first: ${weeks.map((w) => `<span class="${pnlClass(w.profit)}">${wholeDollars(w.profit)}</span> (${w.won}/${w.trades})`).join(" · ")}</small>`;
}

function sortClick(table, holder, render) {
  document.querySelector(`${table} thead`).addEventListener("click", (event) => {
    const th = event.target.closest("th[data-sort]");
    if (!th) return;
    const key = th.dataset.sort;
    const sort = trendState[holder];
    if (sort.key === key) sort.dir = sort.dir === "asc" ? "desc" : "asc";
    else trendState[holder] = { key, dir: TREND_LOW_FIRST.has(key) ? "asc" : "desc" };
    render();
  });
}

sortClick("#trends-table", "sort", renderTrends);
sortClick("#sides-table", "sidesSort", renderSides);
sortClick("#sides-blends", "blendSort", renderSides);
["#sides-root", "#sides-lately"].forEach((id) => document.querySelector(id).addEventListener("change", renderSides));
document.querySelector("#sides-search").addEventListener("input", renderSides);

async function saveTrendSettings() {
  const length = document.querySelector("#trends-length").value.trim();
  const overrides = {};
  document.querySelectorAll("#trends-markets select.trend-override").forEach((select) => {
    if (select.value !== "auto") overrides[select.dataset.root] = select.value;
  });
  trendState.saving = true;
  try {
    await fetch("/api/trend-blends/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        indicator: document.querySelector("#trends-indicator").value,
        timeframe: document.querySelector("#trends-timeframe").value,
        length: length ? Number(length) : null,
        overrides,
        sides: document.querySelector("#trends-sides").value,
      }),
    });
  } finally {
    trendState.saving = false;
  }
  ensureTrends(true);
}

["#trends-indicator", "#trends-timeframe", "#trends-length", "#trends-sides"].forEach((id) => document.querySelector(id).addEventListener("change", saveTrendSettings));
document.querySelector("#trends-markets").addEventListener("change", (event) => {
  if (event.target.closest("select.trend-override")) saveTrendSettings();
});

["#trends-refresh", "#sides-refresh"].forEach((id) => document.querySelector(id).addEventListener("click", async () => {
  await fetch("/api/trend-blends/refresh", { method: "POST" });
  ensureTrends(true);
}));

const tradesState = { data: null, root: "", timeframe: "", chart: null, at: 0, chartAt: 0, chartKey: "", busy: false, chartBusy: false };

function signedMoney(value) {
  if (value == null || !Number.isFinite(Number(value))) return "—";
  const number = Number(value);
  return `${number > 0 ? "+" : ""}${money(number)}`;
}

function pnlClass(value) {
  const number = Number(value);
  if (value == null || !Number.isFinite(number) || number === 0) return "";
  return number > 0 ? "buy" : "sell";
}

function easternTime(iso) {
  if (!iso) return "—";
  const moment = new Date(iso);
  if (Number.isNaN(moment.getTime())) return "—";
  return moment.toLocaleString("en-US", { timeZone: "America/New_York", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit" });
}

// The Notifications page (owner, 2026-11-27): pick a notification, see its addresses in a table, add one above it.
const notifyState = { data: null, at: 0, busy: false, kind: "" };

async function ensureNotifications(force = false) {
  if (!notifyState.busy && (force || Date.now() - notifyState.at >= 30000)) {
    notifyState.busy = true;
    try {
      const response = await fetch("/api/notifications");
      if (response.ok) {
        notifyState.data = await response.json();
        notifyState.at = Date.now();
      }
    } catch (error) {
      // The next refresh tries again.
    } finally {
      notifyState.busy = false;
    }
  }
  renderNotifications();
}

function notifyKind() {
  const kinds = notifyState.data?.kinds || [];
  return kinds.find((kind) => kind.key === notifyState.kind) || kinds[0] || null;
}

function renderNotifications() {
  const data = notifyState.data;
  const select = document.querySelector("#notify-kind");
  if (!select || !data) return;
  const kinds = data.kinds || [];
  const options = kinds.map((kind) => `<option value="${escapeHtml(kind.key)}">${escapeHtml(kind.title)}</option>`).join("");
  if (select.dataset.options !== options) {
    select.innerHTML = options;
    select.dataset.options = options;
  }
  const kind = notifyKind();
  if (!kind) return;
  notifyState.kind = kind.key;
  select.value = kind.key;
  document.querySelector("#notify-about").textContent = kind.about || "";
  const emails = kind.emails || [];
  document.querySelector("#notify-emails").innerHTML = emails.length
    ? `<table class="notify-table"><thead><tr><th>Email</th><th></th></tr></thead><tbody>${emails.map((email) => `
      <tr><td>${escapeHtml(email)}</td><td><button type="button" class="ghost" data-notify-remove="${escapeHtml(email)}">Remove</button></td></tr>`).join("")}</tbody></table>`
    : `<p class="role">No address gets this notification yet.</p>`;
  const checked = document.querySelector("#notify-checked");
  if (checked) checked.textContent = data.checked_at
    ? `Checked every ${data.check_minutes} minutes. Last checked ${data.checked_at}.`
    : `Checked every ${data.check_minutes} minutes, starting a minute after the desk starts.`;
  const sent = document.querySelector("#notify-sent");
  if (sent) {
    const rows = data.sent || [];
    sent.innerHTML = rows.length ? `<table><thead><tr><th>When</th><th>Notification</th><th>Subject</th><th>To</th><th>Sent</th></tr></thead><tbody>${rows.map((row) => `
      <tr><td>${escapeHtml(row.time)}</td><td>${escapeHtml(kinds.find((k) => k.key === row.kind)?.title || row.kind)}</td>
      <td>${escapeHtml(row.subject)}</td><td>${escapeHtml(row.to)}</td><td>${row.sent ? "Yes" : escapeHtml(`No: ${row.reason || ""}`)}</td></tr>`).join("")}</tbody></table>`
      : `<p class="role">No notification email yet.</p>`;
  }
}

async function saveNotification(emails, done) {
  const kind = notifyKind();
  const note = document.querySelector("#notify-note");
  if (!kind) return;
  note.textContent = "Saving…";
  try {
    const response = await fetch("/api/notifications", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind: kind.key, emails }),
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      note.textContent = body.detail || "Not saved.";
      return;
    }
    notifyState.data = body;
    notifyState.at = Date.now();
    note.textContent = done;
    renderNotifications();
  } catch (error) {
    note.textContent = "Not saved: the desk did not answer.";
  }
}

document.querySelector("#notify-kind")?.addEventListener("change", (event) => {
  notifyState.kind = event.target.value;
  document.querySelector("#notify-note").textContent = "";
  renderNotifications();
});

document.querySelector("#notify-add")?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = document.querySelector("#notify-email");
  const email = input.value.trim();
  const kind = notifyKind();
  if (!email || !kind) return;
  if ((kind.emails || []).some((known) => known.toLowerCase() === email.toLowerCase())) {
    document.querySelector("#notify-note").textContent = `${email} already gets this notification.`;
    return;
  }
  await saveNotification([...(kind.emails || []), email], `Added ${email}.`);
  if (notifyKind()?.emails?.includes(email)) input.value = "";
});

document.querySelector("#notify-emails")?.addEventListener("click", (event) => {
  const button = event.target.closest("[data-notify-remove]");
  const kind = notifyKind();
  if (!button || !kind) return;
  const email = button.dataset.notifyRemove;
  if (!window.confirm(`Stop sending "${kind.title}" to ${email}?`)) return;
  saveNotification((kind.emails || []).filter((known) => known !== email), `Removed ${email}.`);
});

async function ensureTrades() {
  if (!tradesState.busy && Date.now() - tradesState.at >= 2000) {
    tradesState.busy = true;
    try {
      const response = await fetch("/api/script-trades");
      if (response.ok) {
        tradesState.data = await response.json();
        tradesState.at = Date.now();
      }
    } catch (error) {
      // The next refresh tries again.
    } finally {
      tradesState.busy = false;
    }
  }
  renderTrades();
  loadTradesChart();
}

function tradesCharts() {
  const charts = tradesState.data?.charts || [];
  if (charts.length) return charts;
  return [{ root: "MNQ", contract: "MNQ1!", timeframe: "5m", open: 0, accounts: [], pnl: 0 }];
}

function renderTradesFeed(feed) {
  const line = document.querySelector("#trades-feed");
  if (!line) return;
  if (!feed) {
    line.textContent = "";
    return;
  }
  if (!feed.used) {
    line.textContent = `NinjaTrader's fills are not being read: ${feed.error || "its database has no accounts"}. Trades come from the TradingView alerts.`;
    line.className = "role warn";
    return;
  }
  const last = feed.last_fill ? new Date(feed.last_fill).toLocaleString([], { timeZone: "America/New_York", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "none";
  const names = (feed.accounts_from_fills || []).length;
  line.textContent = `From NinjaTrader's fills: ${feed.fills} fills on ${feed.accounts} accounts, last fill ${last} New York.` +
    (names ? ` ${names} account${names === 1 ? "" : "s"} on this page use them.` : "") +
    (feed.error ? ` Last read failed (${feed.error}); showing the read before it.` : "");
  line.className = feed.error ? "role warn" : "role";
}

function renderTrades() {
  const data = tradesState.data || {};
  const charts = tradesCharts();
  if (!charts.some((chart) => chart.root === tradesState.root)) {
    tradesState.root = charts[0].root;
    tradesState.timeframe = charts[0].timeframe || "5m";
  }
  const tabs = document.querySelector("#trades-tabs");
  if (tabs) {
    tabs.innerHTML = charts.map((chart) => {
      const live = chart.open ? ` · ${chart.open} open <span class="${pnlClass(chart.pnl)}">${escapeHtml(signedMoney(chart.pnl))}</span>` : "";
      const close = chart.added && !chart.open ? `<button type="button" class="chart-tab-close" data-remove-chart="${escapeHtml(chart.root)}" aria-label="Take the ${escapeHtml(chart.root)} chart off this page">×</button>` : "";
      return `<span class="chart-tab-wrap"><button type="button" class="chart-tab ${chart.root === tradesState.root ? "active" : ""}" data-trades-root="${escapeHtml(chart.root)}" data-trades-frame="${escapeHtml(chart.timeframe || "5m")}">${escapeHtml(chart.root)} ${escapeHtml(chart.timeframe || "")}${live}</button>${close}</span>`;
    }).join("");
  }
  const frame = document.querySelector("#trades-timeframe");
  if (frame && document.activeElement !== frame && tradesState.timeframe) frame.value = tradesState.timeframe;
  renderTradesFeed(data.feed);
  renderTradesPriceStatus();
  renderAnalytics();
  const combined = data.combined;
  const totals = document.querySelector("#trades-totals");
  if (totals) {
    if (!combined) {
      totals.innerHTML = `<p class="hint">No script trade has reached the desk yet.</p>`;
    } else {
      const tile = (label, value, tone = "", note = "") => `<div class="trades-tile"><small>${escapeHtml(label)}</small><strong class="${tone}">${escapeHtml(value)}</strong>${note ? `<small>${escapeHtml(note)}</small>` : ""}</div>`;
      totals.innerHTML = [
        tile("All strategies, profit", signedMoney(combined.profit), pnlClass(combined.profit), `closed ${signedMoney(combined.realized)} · open ${signedMoney(combined.open_pnl)}`),
        tile("Max drawdown", money(combined.max_drawdown), combined.max_drawdown > 0 ? "sell" : "", `from a peak of ${money(combined.peak)}`),
        tile("Drawdown now", money(combined.drawdown_now), combined.drawdown_now > 0 ? "sell" : ""),
        tile("Profit / drawdown", combined.profit_over_drawdown == null ? "—" : String(combined.profit_over_drawdown)),
        tile("Today", signedMoney(combined.day_profit), pnlClass(combined.day_profit), `drawdown ${money(combined.day_max_drawdown)} · the day starts 6pm ET`),
        tile("Closed trades", String(combined.trades), "", combined.win_rate == null ? "" : `${combined.win_rate}% win`),
      ].join("");
    }
  }
  const table = (selector, head, rows, empty) => {
    const element = document.querySelector(selector);
    if (!element) return;
    element.innerHTML = `<thead><tr>${head.map((name) => `<th>${escapeHtml(name)}</th>`).join("")}</tr></thead><tbody>${rows.length ? rows.join("") : `<tr><td colspan="${head.length}">${escapeHtml(empty)}</td></tr>`}</tbody>`;
  };
  const cell = (value, tone = "") => `<td class="${tone}">${escapeHtml(value)}</td>`;
  const price = (value) => (value == null ? "—" : Number(value).toFixed(2));
  const remove = (row) => (row.listed ? `<td><button type="button" class="ghost trades-remove" data-remove-account="${escapeHtml(row.account)}" aria-label="Stop tracking ${escapeHtml(row.account)}">Delete</button></td>` : "<td>not listed</td>");
  // Owner, 2026-11-26: the account, its balance, and its open and closed P&L. Closed P&L counts the trades closed
  // since the balance was entered, so balance + closed + open is the account now.
  // Owner, 2026-12-17: Closed P&L is after the fees entered for the account, as NinjaTrader's cash value is.
  const feeText = (row) => (row.fee == null && row.fee_micro == null ? "not entered" : `${row.fee == null ? "—" : money(row.fee)} / ${row.fee_micro == null ? "—" : money(row.fee_micro)}`);
  table("#trades-accounts", ["Account", "Balance", "Open P&L", "Closed P&L (after fees)", "Fees full / micro", "Now", ""],
    (data.accounts || []).map((row) => `<tr>${cell(row.account)}${cell(row.balance == null ? "—" : money(row.balance))}${cell(signedMoney(row.open_pnl), pnlClass(row.open_pnl))}${cell(signedMoney(row.since_pnl), pnlClass(row.since_pnl))}${cell(feeText(row))}${cell(row.equity == null ? "—" : money(row.equity))}${remove(row)}</tr>`),
    "No account is tracked yet. Add one above.");
  // Owner, 2026-11-26: each contract with its open P&L, and under it the accounts holding it.
  const byContract = {};
  (data.positions || []).forEach((row) => {
    const group = byContract[row.instrument] = byContract[row.instrument] || { instrument: row.instrument, pnl: 0, rows: [], known: true };
    group.rows.push(row);
    if (row.pnl == null) group.known = false; else group.pnl += Number(row.pnl);
  });
  table("#trades-positions", ["Contract", "Open P&L", "Side", "Qty", "Entry", "Last", "Opened (ET)"],
    Object.values(byContract).sort((a, b) => a.instrument.localeCompare(b.instrument)).flatMap((group) => {
      const first = group.rows[0];
      const pnl = group.known ? Math.round(group.pnl * 100) / 100 : null;
      const head = `<tr class="trades-contract"><td><strong>${escapeHtml(group.instrument)}</strong> <small>${group.rows.length} account${group.rows.length === 1 ? "" : "s"}</small></td>${cell(signedMoney(pnl), pnlClass(pnl))}<td></td><td></td><td></td>${cell(`${price(first.last)}${first.price_from && first.price_from !== first.root ? ` (${first.price_from})` : ""}${first.stale ? " (stale)" : ""}`)}<td></td></tr>`;
      return [head, ...group.rows.map((row) => `<tr class="trades-contract-account"><td>&nbsp;&nbsp;${escapeHtml(row.account)}</td>${cell(signedMoney(row.pnl), pnlClass(row.pnl))}${cell(row.side, row.side === "long" ? "buy" : "sell")}${cell(String(row.qty))}${cell(price(row.entry))}<td></td>${cell(easternTime(row.opened))}</tr>`)];
    }),
    "No live positions.");
  table("#trades-strategies", ["Strategy", "Accounts", "Open", "Profit", "Closed", "Max drawdown", "Drawdown now", "Trades", "Win rate", "Expectancy", "Expectancy (R, 1R = average loss)"],
    (data.strategies || []).map((row) => `<tr>${cell(row.strategy)}${cell((row.accounts || []).join(", "))}${cell(String(row.open))}${cell(signedMoney(row.profit), pnlClass(row.profit))}${cell(signedMoney(row.realized), pnlClass(row.realized))}${cell(money(row.max_drawdown))}${cell(money(row.drawdown_now))}${cell(String(row.trades))}${cell(row.win_rate == null ? "—" : `${row.win_rate}%`)}${cell(row.expectancy == null ? "—" : signedMoney(row.expectancy), pnlClass(row.expectancy))}${cell(row.expectancy_r == null ? "—" : rMultiple(row.expectancy_r), pnlClass(row.expectancy_r))}</tr>`),
    "No strategy has a tracked trade yet.");
  table("#trades-closed", ["Closed (ET)", "Account", "Strategy", "Contract", "Side", "Qty", "Entry", "Exit", "P&L"],
    (data.trades || []).slice(0, 50).map((row) => `<tr>${cell(easternTime(row.closed))}${cell(row.account)}${cell(row.strategy || "—")}${cell(row.instrument)}${cell(row.side, row.side === "long" ? "buy" : "sell")}${cell(String(row.qty))}${cell(price(row.entry))}${cell(price(row.exit))}${cell(signedMoney(row.pnl), pnlClass(row.pnl))}</tr>`),
    "No closed trades yet.");
}

async function loadTradesChart() {
  const root = tradesState.root;
  const frame = tradesState.timeframe || "5m";
  if (!root) return;
  const key = `${root}|${frame}`;
  if (tradesState.chartBusy || (key === tradesState.chartKey && Date.now() - tradesState.chartAt < 5000)) {
    drawTradesChart();
    return;
  }
  tradesState.chartBusy = true;
  try {
    const response = await fetch(`/api/chart?contract=${encodeURIComponent(`${root}1!`)}&timeframe=${encodeURIComponent(frame)}&limit=400`);
    const payload = await response.json().catch(() => ({}));
    if (`${tradesState.root}|${tradesState.timeframe || "5m"}` === key) {
      tradesState.chart = response.ok ? payload : { candles: [], note: payload.detail || "The chart did not load." };
      tradesState.chartKey = key;
      tradesState.chartAt = Date.now();
    }
  } catch (error) {
    // The next refresh tries again.
  } finally {
    tradesState.chartBusy = false;
  }
  drawTradesChart();
}

function drawTradesChart() {
  const canvas = document.querySelector("#trades-canvas");
  const stage = document.querySelector(".trades-stage");
  if (!canvas || !stage || state.channel !== "live") return;
  const width = Math.max(320, Math.floor(stage.clientWidth || 320));
  const height = Math.max(240, Math.floor(stage.clientHeight || 460));
  if (canvas.width !== width) canvas.width = width;
  if (canvas.height !== height) canvas.height = height;
  const context = canvas.getContext("2d");
  context.fillStyle = "#0d1117";
  context.fillRect(0, 0, width, height);
  context.font = "11px Segoe UI, sans-serif";
  const payload = tradesState.chart;
  const readout = document.querySelector("#trades-readout");
  const items = payload ? withGaps(payload.candles || [], payload.timeframe || tradesState.timeframe) : [];
  const fit = Math.max(40, Math.min(240, Math.floor(width / 7)));
  const shown = items.slice(-Math.max(24, Math.min(items.length, tradesState.visible || fit)));
  if (!shown.some((item) => item.kind === "candle")) {
    context.fillStyle = "#d5dde6";
    context.font = "16px Segoe UI, sans-serif";
    context.fillText(payload ? (payload.note || `No ${tradesState.root} prices yet.`) : "Loading candles…", 24, 40);
    if (readout) readout.textContent = "";
    return;
  }
  const pad = { top: 12, right: 78, bottom: 22, left: 8 };
  const slot = (width - pad.left - pad.right) / shown.length;
  const volume = (payload.indicators || []).includes("volume");
  const usable = height - pad.top - pad.bottom - (volume ? 8 : 0);
  const priceBox = { top: pad.top, height: volume ? usable * 0.8 : usable };
  const open = (tradesState.data?.positions || []).filter((row) => row.root === tradesState.root);
  // One marker per entry: the accounts a script trades at the same price share it, like one TradingView position.
  const groups = new Map();
  open.forEach((row) => {
    const key = `${row.side}|${row.entry}|${row.strategy || ""}`;
    const group = groups.get(key) || { side: row.side, entry: Number(row.entry), opened: row.opened_ms, qty: 0, pnl: 0, accounts: [] };
    group.qty += Number(row.qty) || 0;
    group.pnl += Number(row.pnl) || 0;
    group.accounts.push(row.account);
    groups.set(key, group);
  });
  context.strokeStyle = "#1e2a3a";
  context.fillStyle = "#8b98a5";
  const y = drawPrice(context, shown, [], priceBox, slot, pad, width, [...groups.values()].map((group) => group.entry));
  if (volume) drawHistogram(context, shown, { top: pad.top + priceBox.height + 8, height: usable - priceBox.height }, slot, pad, width, "v", "Volume");
  if (y) [...groups.values()].forEach((group) => drawPositionMarker(context, shown, group, y, slot, pad, width));
  const first = shown.find((item) => item.kind === "candle");
  const last = [...shown].reverse().find((item) => item.kind === "candle");
  context.fillStyle = "#8b98a5";
  if (first) context.fillText(first.candle.et, pad.left, height - 6);
  if (last) context.fillText(last.candle.et, width - 180, height - 6);
  if (readout && last) {
    const live = open.length ? `  ${open.length} live position${open.length === 1 ? "" : "s"}` : "  no live position";
    readout.textContent = `${tradesState.root} ${payload.timeframe}  ${last.candle.et} ET  last ${Number(last.candle.c).toFixed(2)}${live}`;
  }
}

// The TradingView position marker: a line at the entry from the entry candle, and a box with the side,
// the contracts and the live P&L in dollars.
function drawPositionMarker(context, shown, group, y, slot, pad, width) {
  if (!Number.isFinite(group.entry)) return;
  let index = 0;
  shown.forEach((item, at) => {
    if (item.kind === "candle" && group.opened != null && Date.parse(item.candle.t) <= group.opened) index = at;
  });
  const x = pad.left + index * slot + slot / 2;
  const yy = y(group.entry);
  const blue = "#2962ff";
  context.strokeStyle = blue;
  context.setLineDash([4, 3]);
  context.beginPath();
  context.moveTo(x, yy);
  context.lineTo(width - pad.right, yy);
  context.stroke();
  context.setLineDash([]);
  context.fillStyle = blue;
  context.fillRect(width - pad.right + 2, yy - 8, 70, 16);
  context.fillStyle = "#fff";
  context.fillText(group.entry.toFixed(2), width - pad.right + 6, yy + 4);
  context.font = "12px Segoe UI, sans-serif";
  const parts = [group.side === "long" ? "▲" : "▼", String(group.qty), `${group.pnl >= 0 ? "+" : ""}${group.pnl.toFixed(2)} USD`];
  const widths = parts.map((text) => context.measureText(text).width + 14);
  const boxH = 20;
  let left = Math.min(Math.max(pad.left, x + 6), width - pad.right - widths.reduce((sum, w) => sum + w, 0) - 4);
  const top = yy - boxH / 2;
  parts.forEach((text, at) => {
    const w = widths[at];
    context.fillStyle = at === 2 ? "#0d1117" : blue;
    context.strokeStyle = blue;
    context.fillRect(left, top, w, boxH);
    context.strokeRect(left, top, w, boxH);
    context.fillStyle = at === 2 ? (group.pnl >= 0 ? "#26a69a" : "#ef5350") : "#fff";
    context.fillText(text, left + 7, top + 14);
    left += w;
  });
  context.font = "11px Segoe UI, sans-serif";
  if (group.accounts.length > 1) {
    context.fillStyle = "#8b98a5";
    context.fillText(`${group.accounts.length} accounts`, Math.max(pad.left, x + 6), top + boxH + 12);
  }
}

document.querySelector("#trades-tabs")?.addEventListener("click", (event) => {
  const tab = event.target.closest("[data-trades-root]");
  if (!tab) return;
  tradesState.root = tab.dataset.tradesRoot;
  tradesState.timeframe = tab.dataset.tradesFrame || tradesState.timeframe;
  tradesState.chart = null;
  renderTrades();
  loadTradesChart();
});

document.querySelector("#trades-timeframe")?.addEventListener("change", (event) => {
  tradesState.timeframe = event.target.value;
  tradesState.chart = null;
  loadTradesChart();
});

async function tradesAccountCall(url, body) {
  const note = document.querySelector("#trades-account-note");
  try {
    const response = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      if (note) note.textContent = payload.detail || "The account was not saved.";
      return false;
    }
    if (payload.view) {
      tradesState.data = payload.view;
      tradesState.at = Date.now();
    }
    renderTrades();
    return true;
  } catch (error) {
    if (note) note.textContent = "The desk did not answer. Try again.";
    return false;
  }
}

document.querySelector("#trades-account-form")?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  const account = form.account.value.trim();
  const balance = form.balance.value === "" ? null : Number(form.balance.value);
  const fee = form.fee && form.fee.value !== "" ? Number(form.fee.value) : null;
  const fee_micro = form.fee_micro && form.fee_micro.value !== "" ? Number(form.fee_micro.value) : null;
  const saved = await tradesAccountCall("/api/script-trades/accounts", { account, balance, scripts: form.scripts.value.trim(), fee, fee_micro });
  if (saved) {
    form.reset();
    const note = document.querySelector("#trades-account-note");
    if (note) note.textContent = `${account} is tracked. Its script alerts show here from now on.`;
  }
});

document.querySelector("#trades-accounts")?.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-remove-account]");
  if (!button) return;
  const account = button.dataset.removeAccount;
  if (!window.confirm(`Stop tracking ${account}? Its trades stay saved and come back if you add it again. Nothing is sent to the account.`)) return;
  const removed = await tradesAccountCall(`/api/script-trades/accounts/${encodeURIComponent(account)}/remove`);
  const note = document.querySelector("#trades-account-note");
  if (removed && note) note.textContent = `${account} is no longer tracked.`;
});

// ===== LIVE TRADES: CHARTS, COLUMN WIDTH AND ANALYTICS (owner, 2026-11-14) =====

// The price alert that feeds a contract's chart. It records the candle and never places an order (id=desk-bar).
function priceAlertMessage(root) {
  return `id=desk-bar;
account=PRICE_FEED;
instrument=${root}1!;
timeframe={{interval}};
time={{time}};
open={{open}};
high={{high}};
low={{low}};
price={{close}};
volume={{volume}};`;
}

function renderTradesPriceStatus() {
  const chart = tradesCharts().find((item) => item.root === tradesState.root);
  const status = document.querySelector("#trades-price-status");
  const sample = document.querySelector("#trades-price-alert");
  const label = document.querySelector("#trades-price-root");
  if (!chart || !status) return;
  if (label) label.textContent = chart.root;
  if (sample && sample.dataset.root !== chart.root) {
    sample.textContent = priceAlertMessage(chart.root);
    sample.dataset.root = chart.root;
  }
  const at = chart.last_time ? easternTime(chart.last_time) : "";
  if (chart.prices_live) status.textContent = `${chart.root} prices are arriving: last ${Number(chart.last).toFixed(2)} at ${at} ET.`;
  else if (chart.last != null) status.textContent = `No ${chart.root} price in the last 2 minutes (last ${Number(chart.last).toFixed(2)} at ${at} ET). The market may be closed, or the chart's price alert is off.`;
  else status.textContent = `No ${chart.root} price has reached the desk yet. Put the price alert below on TradingView's ${chart.root} chart so this chart can draw and the open P&L can update.`;
}

document.querySelector("#trades-chart-form")?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  const note = document.querySelector("#trades-chart-note");
  try {
    const response = await fetch("/api/script-trades/charts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: form.text.value, timeframe: form.timeframe.value || null }),
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      if (note) note.textContent = payload.detail || "The chart was not added.";
      return;
    }
    const chart = payload.chart || {};
    tradesState.data = payload.view || tradesState.data;
    tradesState.at = Date.now();
    tradesState.root = chart.root || tradesState.root;
    tradesState.timeframe = chart.timeframe || tradesState.timeframe;
    tradesState.chart = null;
    form.reset();
    const named = (chart.accounts || []).length ? ` Accounts in the message: ${chart.accounts.join(", ")}.` : "";
    const missing = (chart.untracked || []).length ? ` Not tracked yet, add them under Accounts: ${chart.untracked.join(", ")}.` : "";
    if (note) note.textContent = `${chart.root} chart added (the key in a pasted message is not kept).${named}${missing}`;
    renderTrades();
    loadTradesChart();
  } catch (error) {
    if (note) note.textContent = "The desk did not answer. Try again.";
  }
});

document.querySelector("#trades-tabs")?.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-remove-chart]");
  if (!button) return;
  event.stopPropagation();
  const root = button.dataset.removeChart;
  if (!window.confirm(`Take the ${root} chart off this page? Its trades stay saved.`)) return;
  const response = await fetch(`/api/script-trades/charts/${encodeURIComponent(root)}/remove`, { method: "POST" });
  const payload = await response.json().catch(() => ({}));
  if (response.ok && payload.view) {
    tradesState.data = payload.view;
    tradesState.at = Date.now();
    if (tradesState.root === root) tradesState.root = "";
    tradesState.chart = null;
    renderTrades();
    loadTradesChart();
  }
}, true);

document.querySelector("#trades-price-copy")?.addEventListener("click", async () => {
  const text = document.querySelector("#trades-price-alert")?.textContent || "";
  const note = document.querySelector("#trades-chart-note");
  try {
    await navigator.clipboard.writeText(text);
    if (note) note.textContent = "Price alert message copied.";
  } catch (error) {
    if (note) note.textContent = "Select the message and copy it.";
  }
});

["in", "out", "all"].forEach((kind) => {
  document.querySelector(`#trades-zoom-${kind}`)?.addEventListener("click", () => {
    const total = (tradesState.chart?.candles || []).length || 400;
    const current = tradesState.visible || 120;
    if (kind === "all") tradesState.visible = total;
    else if (kind === "in") tradesState.visible = Math.max(24, Math.round(current * 0.7));
    else tradesState.visible = Math.min(total, Math.round(current * 1.4));
    drawTradesChart();
  });
});

// The report column on the right can be dragged wider or narrower, or folded away. Live trades starts folded,
// so the chart has the whole width. Each page group remembers its own width in this browser.
const REPORT_DEFAULT = 320;
function reportKey() {
  return `deskReportWidth:${state.channel === "live" ? "live" : "desk"}`;
}

function readReportWidth() {
  try {
    const saved = window.localStorage.getItem(reportKey());
    if (saved != null && saved !== "") return Number(saved);
  } catch (error) {
    // Storage can be blocked; the default is used.
  }
  return state.channel === "live" ? 0 : REPORT_DEFAULT;
}

function applyReportWidth(width) {
  const app = document.querySelector(".app");
  if (!app) return;
  const value = Math.max(0, Math.min(720, Math.round(Number(width) || 0)));
  const folded = value < 120;
  app.classList.toggle("report-folded", folded);
  app.style.setProperty("--report-width", folded ? "14px" : `${value}px`);
  const handle = document.querySelector("#report-handle");
  if (handle) {
    handle.setAttribute("aria-expanded", folded ? "false" : "true");
    handle.title = folded ? "Open the report column (drag or click)" : "Drag to resize the report column. Double-click to fold it.";
  }
  if (state.channel === "live") requestAnimationFrame(() => drawTradesChart());
  if (state.channel === "chart" && state.chartData) requestAnimationFrame(() => { fitChartCanvas(); drawCandles(state.chartData); });
}

function saveReportWidth(width) {
  try {
    window.localStorage.setItem(reportKey(), String(Math.round(width)));
  } catch (error) {
    // Not remembered when storage is blocked.
  }
}

let reportChannel = "";
function syncReportWidth() {
  if (reportChannel === state.channel) return;
  reportChannel = state.channel;
  applyReportWidth(readReportWidth());
}

(function wireReportHandle() {
  const handle = document.querySelector("#report-handle");
  if (!handle) return;
  let dragging = false;
  let moved = false;
  handle.addEventListener("pointerdown", (event) => {
    dragging = true;
    moved = false;
    handle.setPointerCapture(event.pointerId);
    document.body.classList.add("resizing-columns");
  });
  handle.addEventListener("pointermove", (event) => {
    if (!dragging) return;
    moved = true;
    const width = window.innerWidth - event.clientX;
    applyReportWidth(width < 120 ? 0 : width);
  });
  const finish = (event) => {
    if (!dragging) return;
    dragging = false;
    document.body.classList.remove("resizing-columns");
    if (!moved) {
      const folded = document.querySelector(".app")?.classList.contains("report-folded");
      const width = folded ? REPORT_DEFAULT : 0;
      applyReportWidth(width);
      saveReportWidth(width);
      return;
    }
    const width = window.innerWidth - event.clientX;
    saveReportWidth(width < 120 ? 0 : width);
  };
  handle.addEventListener("pointerup", finish);
  handle.addEventListener("pointercancel", finish);
  handle.addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight", "Enter", " "].includes(event.key)) return;
    event.preventDefault();
    const app = document.querySelector(".app");
    const now = app?.classList.contains("report-folded") ? 0 : parseInt(getComputedStyle(app).getPropertyValue("--report-width"), 10) || REPORT_DEFAULT;
    let next = now;
    if (event.key === "ArrowLeft") next = Math.max(now, 120) + 40;
    else if (event.key === "ArrowRight") next = now - 40 < 120 ? 0 : now - 40;
    else next = now ? 0 : REPORT_DEFAULT;
    applyReportWidth(next);
    saveReportWidth(next);
  });
})();
setInterval(syncReportWidth, 300);

// ----- Analytics: every strategy combined, each strategy, each account -----
const AN_COLORS = { line: "#4c8dff", up: "#26a69a", down: "#ef5350", grid: "#1e2a3a", axis: "#8b98a5", bg: "#0d1117" };
let analyticsStamp = "";
const analyticsDraw = new Map();

function anTile(label, value, tone = "") {
  return `<div class="an-stat"><small>${escapeHtml(label)}</small><strong class="${tone}">${escapeHtml(value)}</strong></div>`;
}

function anCard(entry, key) {
  const pf = entry.profit_factor == null ? "—" : String(entry.profit_factor);
  const stats = [
    anTile("Profit", signedMoney(entry.profit), pnlClass(entry.profit)),
    anTile("Closed", signedMoney(entry.closed_profit), pnlClass(entry.closed_profit)),
    anTile("Open", signedMoney(entry.open_pnl), pnlClass(entry.open_pnl)),
    anTile("Max drawdown", money(entry.max_drawdown), entry.max_drawdown > 0 ? "sell" : ""),
    anTile("Trades", `${entry.trades} (${entry.wins} won, ${entry.losses} lost)`),
    anTile("Win rate", entry.win_rate == null ? "—" : `${entry.win_rate}%`),
    anTile("Profit factor", pf),
    anTile("Expectancy", entry.expectancy == null ? "—" : `${signedMoney(entry.expectancy)} a trade`, pnlClass(entry.expectancy)),
    anTile("Expectancy (R)", entry.expectancy_r == null ? "—" : `${rMultiple(entry.expectancy_r)} (1R = average loss)`, pnlClass(entry.expectancy_r)),
    anTile("Average win", entry.avg_win == null ? "—" : signedMoney(entry.avg_win), "buy"),
    anTile("Average loss", entry.avg_loss == null ? "—" : signedMoney(entry.avg_loss), "sell"),
    anTile("Best / worst", `${entry.best == null ? "—" : signedMoney(entry.best)} / ${entry.worst == null ? "—" : signedMoney(entry.worst)}`),
    anTile("Longs", `${entry.long.trades} · ${signedMoney(entry.long.pnl)}`, pnlClass(entry.long.pnl)),
    anTile("Shorts", `${entry.short.trades} · ${signedMoney(entry.short.pnl)}`, pnlClass(entry.short.pnl)),
  ].join("");
  const charts = entry.trades
    ? `<figure class="an-figure"><figcaption>Equity after each closed trade, and the drawdown from its peak</figcaption><div class="an-plot"><canvas class="an-canvas" data-an="equity" data-key="${escapeHtml(key)}" height="240"></canvas><div class="an-tip" hidden></div></div></figure>
       <figure class="an-figure"><figcaption>Profit by trading day (the day starts 6pm ET)</figcaption><div class="an-plot"><canvas class="an-canvas" data-an="days" data-key="${escapeHtml(key)}" height="150"></canvas><div class="an-tip" hidden></div></div></figure>`
    : `<p class="hint">No closed trade yet. The charts start with the first closed trade.</p>`;
  return `<article class="an-card"><header><h4>${escapeHtml(entry.name)}</h4><strong class="${pnlClass(entry.profit)}">${escapeHtml(signedMoney(entry.profit))}</strong></header><div class="an-stats">${stats}</div>${charts}</article>`;
}

function renderAnalytics() {
  const box = document.querySelector("#trades-analytics");
  const analytics = tradesState.data?.analytics;
  if (!box || !analytics) return;
  const stamp = JSON.stringify(analytics);
  if (stamp === analyticsStamp && box.childElementCount) return;
  analyticsStamp = stamp;
  const entries = new Map();
  entries.set("combined", analytics.combined);
  (analytics.strategies || []).forEach((entry, index) => entries.set(`strategy-${index}`, entry));
  (analytics.accounts || []).forEach((entry, index) => entries.set(`account-${index}`, entry));
  const group = (title, prefix, list) => `<section class="an-group"><h3>${escapeHtml(title)}</h3>${list.length ? `<div class="an-grid">${list.map((entry, index) => anCard(entry, `${prefix}-${index}`)).join("")}</div>` : `<p class="hint">Nothing tracked yet.</p>`}</section>`;
  box.innerHTML = `<section class="an-group"><h3>All strategies combined</h3>${anCard(analytics.combined, "combined")}</section>`
    + group("Each strategy", "strategy", analytics.strategies || [])
    + group("Each account", "account", analytics.accounts || []);
  analyticsDraw.clear();
  box.querySelectorAll("canvas.an-canvas").forEach((canvas) => {
    const entry = entries.get(canvas.dataset.key);
    if (!entry) return;
    const draw = canvas.dataset.an === "equity" ? (hover) => drawEquity(canvas, entry, hover) : (hover) => drawDays(canvas, entry, hover);
    analyticsDraw.set(canvas, draw);
    canvas.addEventListener("pointerleave", () => draw(null));
    draw(null);
  });
}

function anContext(canvas) {
  const ratio = window.devicePixelRatio || 1;
  const width = Math.max(240, canvas.clientWidth || canvas.parentElement.clientWidth || 240);
  const height = Number(canvas.getAttribute("height")) || 200;
  canvas.style.height = `${height}px`;
  if (canvas.width !== Math.round(width * ratio)) canvas.width = Math.round(width * ratio);
  if (Number(canvas.dataset.cssHeight) !== height) {
    canvas.dataset.cssHeight = String(height);
  }
  canvas.height = Math.round(height * ratio);
  canvas.style.height = `${height}px`;
  const context = canvas.getContext("2d");
  context.setTransform(ratio, 0, 0, ratio, 0, 0);
  context.fillStyle = AN_COLORS.bg;
  context.fillRect(0, 0, width, height);
  context.font = "11px Segoe UI, sans-serif";
  return { context, width, height };
}

// ceilingZero: a drawdown pane, whose top is $0 (a drawdown is never above zero).
function anScale(values, top, bottom, ceilingZero = false) {
  let min = Math.min(0, ...values);
  let max = ceilingZero ? 0 : Math.max(0, ...values);
  if (max === min) min = max - 1;
  const pad = (max - min) * 0.08;
  min -= pad;
  if (!ceilingZero) max += pad;
  return { y: (value) => top + ((max - value) / (max - min)) * (bottom - top), min, max };
}

function anAxis(context, scale, top, bottom, left, right, ticks = 3) {
  context.strokeStyle = AN_COLORS.grid;
  context.fillStyle = AN_COLORS.axis;
  context.lineWidth = 1;
  for (let step = 0; step <= ticks; step += 1) {
    const value = scale.min + ((scale.max - scale.min) * step) / ticks;
    const yy = scale.y(value);
    context.beginPath();
    context.moveTo(left, yy);
    context.lineTo(right, yy);
    context.stroke();
    context.fillText(compactMoney(value), right + 6, yy + 4);
  }
  context.setLineDash([3, 3]);
  context.strokeStyle = "#5b6675";
  context.beginPath();
  context.moveTo(left, scale.y(0));
  context.lineTo(right, scale.y(0));
  context.stroke();
  context.setLineDash([]);
}

function compactMoney(value) {
  const number = Number(value) || 0;
  const size = Math.abs(number);
  const text = size >= 1000 ? `${(size / 1000).toFixed(size >= 10000 ? 0 : 1)}k` : size.toFixed(0);
  return `${number < 0 ? "-" : ""}$${text}`;
}

function drawEquity(canvas, entry, hover) {
  const { context, width, height } = anContext(canvas);
  const points = [{ equity: 0, drawdown: 0 }, ...(entry.points || [])];
  const left = 10;
  const right = width - 62;
  const split = Math.round(height * 0.66);
  const x = (index) => left + (index / Math.max(1, points.length - 1)) * (right - left);
  const equity = anScale(points.map((point) => point.equity), 10, split - 10);
  const fall = anScale(points.map((point) => point.drawdown), split + 8, height - 8, true);
  anAxis(context, equity, 10, split - 10, left, right);
  anAxis(context, fall, split + 8, height - 8, left, right, 2);
  // The drawdown pane: the fall from the equity's peak, filled to zero.
  context.fillStyle = "rgba(239, 83, 80, 0.28)";
  context.beginPath();
  context.moveTo(x(0), fall.y(0));
  points.forEach((point, index) => context.lineTo(x(index), fall.y(point.drawdown)));
  context.lineTo(x(points.length - 1), fall.y(0));
  context.closePath();
  context.fill();
  context.strokeStyle = AN_COLORS.down;
  context.lineWidth = 1.5;
  context.beginPath();
  points.forEach((point, index) => (index ? context.lineTo(x(index), fall.y(point.drawdown)) : context.moveTo(x(index), fall.y(point.drawdown))));
  context.stroke();
  // The equity line.
  context.strokeStyle = AN_COLORS.line;
  context.lineWidth = 2;
  context.lineJoin = "round";
  context.beginPath();
  points.forEach((point, index) => (index ? context.lineTo(x(index), equity.y(point.equity)) : context.moveTo(x(index), equity.y(point.equity))));
  context.stroke();
  context.fillStyle = AN_COLORS.axis;
  context.fillText("Equity", left + 2, 22);
  context.fillText("Drawdown", left + 2, split + 20);
  const last = points[points.length - 1];
  context.fillStyle = AN_COLORS.line;
  context.beginPath();
  context.arc(x(points.length - 1), equity.y(last.equity), 4, 0, Math.PI * 2);
  context.fill();
  if (hover != null && hover > 0) {
    const point = points[hover];
    const xx = x(hover);
    context.strokeStyle = "#c5d0dc";
    context.lineWidth = 1;
    context.beginPath();
    context.moveTo(xx, 6);
    context.lineTo(xx, height - 6);
    context.stroke();
    context.fillStyle = AN_COLORS.line;
    context.beginPath();
    context.arc(xx, equity.y(point.equity), 4, 0, Math.PI * 2);
    context.fill();
    showAnTip(canvas, xx, `Trade ${hover} · ${easternTime(point.t)} ET<br>${escapeHtml(point.account || "")}${point.strategy ? ` · ${escapeHtml(point.strategy)}` : ""}<br>${escapeHtml(point.side || "")} ${escapeHtml(signedMoney(point.pnl))} · equity ${escapeHtml(signedMoney(point.equity))} · drawdown ${escapeHtml(money(Math.abs(point.drawdown)))}`);
  } else {
    hideAnTip(canvas);
  }
  canvas.anIndex = (offsetX) => Math.max(0, Math.min(points.length - 1, Math.round(((offsetX - left) / (right - left)) * (points.length - 1))));
}

function drawDays(canvas, entry, hover) {
  const { context, width, height } = anContext(canvas);
  const days = entry.days || [];
  const left = 10;
  const right = width - 62;
  const scale = anScale(days.map((day) => day.pnl), 10, height - 20);
  anAxis(context, scale, 10, height - 20, left, right, 2);
  const slot = (right - left) / Math.max(1, days.length);
  const bar = Math.max(2, Math.min(36, slot - 2));
  days.forEach((day, index) => {
    const xx = left + index * slot + (slot - bar) / 2;
    const top = scale.y(Math.max(0, day.pnl));
    const bottom = scale.y(Math.min(0, day.pnl));
    context.fillStyle = day.pnl >= 0 ? AN_COLORS.up : AN_COLORS.down;
    context.globalAlpha = hover == null || hover === index ? 1 : 0.55;
    context.fillRect(xx, top, bar, Math.max(1, bottom - top));
    context.globalAlpha = 1;
  });
  if (days.length) {
    context.fillStyle = AN_COLORS.axis;
    context.fillText(days[0].day || "", left, height - 5);
    if (days.length > 1) context.fillText(days[days.length - 1].day || "", Math.max(left + 80, right - 70), height - 5);
  }
  if (hover != null && days[hover]) {
    const day = days[hover];
    showAnTip(canvas, left + hover * slot + slot / 2, `${escapeHtml(day.day)} · ${escapeHtml(signedMoney(day.pnl))} over ${day.trades} trade${day.trades === 1 ? "" : "s"}`);
  } else {
    hideAnTip(canvas);
  }
  canvas.anIndex = (offsetX) => {
    const index = Math.floor((offsetX - left) / slot);
    return index >= 0 && index < days.length ? index : null;
  };
}

function showAnTip(canvas, x, html) {
  const tip = canvas.parentElement.querySelector(".an-tip");
  if (!tip) return;
  tip.innerHTML = html;
  tip.hidden = false;
  const width = canvas.clientWidth;
  tip.style.left = `${Math.min(Math.max(4, x + 10), Math.max(4, width - tip.offsetWidth - 4))}px`;
}

function hideAnTip(canvas) {
  const tip = canvas.parentElement?.querySelector(".an-tip");
  if (tip) tip.hidden = true;
}

document.querySelector("#trades-analytics")?.addEventListener("pointermove", (event) => {
  const canvas = event.target.closest("canvas.an-canvas");
  if (!canvas || !canvas.anIndex) return;
  const draw = analyticsDraw.get(canvas);
  if (draw) draw(canvas.anIndex(event.offsetX));
});


window.addEventListener("resize", () => {
  if (state.channel === "live") analyticsDraw.forEach((draw) => draw(null));
});

// Research instruments: the owner pauses one (GC, NQ) so the chart engines focus on the others (owner, 2026-11-14).
const researchRootsEl = document.querySelector("#research-roots");

function renderResearchRoots(view) {
  if (!view || !Array.isArray(view.instruments)) return;
  pausedRoots = new Set(view.instruments.filter((row) => row.paused).map((row) => String(row.root).toUpperCase()));
  if (!researchRootsEl) return;
  researchRootsEl.innerHTML = "<small>Research</small>" + view.instruments.map((row) => {
    const label = row.paused ? `${row.root} paused` : row.root;
    const tip = row.paused ? `Resume ${row.root} research` : `Pause ${row.root} research; its engines help the other instruments`;
    return `<button type="button" class="research-root ${row.paused ? "paused" : ""}" data-research-root="${escapeHtml(row.root)}" data-paused="${row.paused ? "1" : ""}" aria-pressed="${row.paused ? "true" : "false"}" title="${escapeHtml(tip)}">${escapeHtml(label)}</button>`;
  }).join("");
}

async function loadResearchRoots() {
  try {
    const response = await fetch("/api/research/instruments");
    if (response.ok) renderResearchRoots(await response.json());
  } catch (error) {
    /* the next poll tries again */
  }
}

if (researchRootsEl) {
  researchRootsEl.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-research-root]");
    if (!button || button.disabled) return;
    button.disabled = true;
    const action = button.dataset.paused ? "resume" : "pause";
    try {
      const response = await fetch(`/api/research/instruments/${encodeURIComponent(button.dataset.researchRoot)}/${action}`, { method: "POST" });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.detail || "That did not reach the desk.");
      renderResearchRoots(body);
    } catch (error) {
      button.disabled = false;
      nowText.textContent = error.message || "That did not reach the desk. Try the button again.";
    }
  });
  loadResearchRoots();
  setInterval(loadResearchRoots, 30000);
}


// Weekly strategies (owner, 2026-11-30): the weekly blends one strategy at a time, by instrument. It reads the same
// saved table as the Weekly blends tab: each strategy's version that won the most last week.
const singlesState = { market: "", inWeek: true, sort: { key: "rank", dir: "asc" } };
// Text columns and the rank read A to Z / 1 first; every number column reads highest first on the first click.
const SINGLES_LOW_FIRST = new Set(["rank", "title", "chart", "version"]);

function singlesValue(row, key) {
  if (key === "rank") return row._rank;
  if (key === "chart") return `${row.root} ${row.timeframe}`;
  if (key === "version") return (typeof VERSION_WORDS !== "undefined" && VERSION_WORDS[row.version]) || "Both sides";
  if (key === "in_week") return row.in_week ? 1 : 0;
  if (key === "expectancy") return libraryExpectancy(row);
  if (key === "best_version") {
    const wins = Object.values(row.versions || {}).map((v) => v.win).filter((w) => w != null);
    return wins.length ? Math.max(...wins) : null;
  }
  if (key === "size50k" || key === "size100k") {
    const sized = row.in_week ? (row.accounts || {})[key === "size50k" ? "50k" : "100k"] : null;
    return sized ? sized.last_week : null;
  }
  return row[key];
}

// The week is ranked only on a full week of alert candles (owner, 2026-12-11: the alerts stopped Dec 7 to Dec 10).
function singlesHoleNote(rows) {
  const markets = [...new Set(rows.filter((row) => (row.data_holes || []).length).map((row) => row.root))].sort();
  return markets.length ? ` Alert candles are missing from last week on ${markets.join(", ")}, so strategies there are not put in for the week until a full week has arrived.` : "";
}

async function ensureSingles(force = false) {
  if (!blendsState.data || force || Date.now() - blendsState.at >= 15000) {
    if (!blendsState.busy) {
      blendsState.busy = true;
      try {
        const response = await fetch("/api/weekly-blends");
        if (response.ok) {
          blendsState.data = await response.json();
          blendsState.at = Date.now();
        }
      } catch (error) {
        // The next refresh tries again.
      } finally {
        blendsState.busy = false;
      }
    }
  }
  renderSingles();
}

function singleSize(sized) {
  if (!sized) return `<span class="muted">does not fit</span>`;
  const won = sized.trades ? ` · ${Math.round(100 * sized.won / sized.trades)}% of ${sized.trades}` : "";
  return `<strong>${escapeHtml(sized.size)}</strong> ${wholeDollars(sized.last_week)}<small>at risk ${wholeDollars(sized.at_risk)} if stopped once${won}${sized.breaches ? ` · trail breached on ${sized.breaches} of ${sized.starts} start days` : ""}</small>`;
}

function renderSingles() {
  const data = blendsState.data || {};
  const rows = data.strategies || [];
  const select = document.querySelector("#singles-market");
  const counts = {};
  rows.forEach((row) => {
    const market = row.market || row.root;
    if (!counts[market]) counts[market] = { all: 0, week: 0 };
    counts[market].all += 1;
    if (row.in_week) counts[market].week += 1;
  });
  const markets = Object.keys(counts).sort();
  fillBarsImportRoots(rows);
  const options = `<option value="">All instruments (${rows.filter((r) => r.in_week).length} in for the week)</option>` + markets.map((market) => `<option value="${escapeHtml(market)}">${escapeHtml(market)} (${counts[market].week} in for the week of ${counts[market].all})</option>`).join("");
  if (select.dataset.options !== options) {
    select.innerHTML = options;
    select.dataset.options = options;
    select.value = markets.includes(singlesState.market) ? singlesState.market : "";
  }
  document.querySelector("#singles-in-week").checked = singlesState.inWeek;
  const shown = rows
    .filter((row) => !singlesState.market || (row.market || row.root) === singlesState.market)
    .filter((row) => !singlesState.inWeek || row.in_week)
    .sort((a, b) => (b.in_week - a.in_week) || ((b.win1 ?? -1) - (a.win1 ?? -1)) || ((b.chart_week ?? -1e12) - (a.chart_week ?? -1e12)))
    .map((row, index) => ({ ...row, _rank: index + 1 }));
  // The desk's order (in for the week, last week's win rate, then profit) is the rank; a column click re-sorts.
  sortBy(shown, singlesState.sort, singlesValue);
  markSorted("#singles-table", singlesState.sort);
  const status = data.status || {};
  document.querySelector("#singles-status").textContent = data.computed_at
    ? `Computed ${data.computed_at} from ${data.measured ?? rows.length} strategies; ${data.in_week ?? 0} are in for the week.${status.running ? " The Blend researcher is working on the next run." : ""}${singlesHoleNote(rows)}`
    : "The first run has not finished yet.";
  const words = typeof VERSION_WORDS !== "undefined" ? VERSION_WORDS : {};
  document.querySelector("#singles-table tbody").innerHTML = shown.map((row, index) => {
    const versions = Object.entries(row.versions || {}).map(([name, v]) => `${escapeHtml(words[name] || name)}: ${v.win == null ? "no trades" : `${v.win}% of ${v.trades}, ${wholeDollars(v.profit)}`}`).join("<br>");
    const accounts = row.accounts || {};
    return `<tr>
      <td>${row._rank}</td>
      <td><a href="#" class="script-link" data-blend-script="${escapeHtml(row.key)}" title="View or copy the script, with its version set">${escapeHtml(row.title)}</a><small>${escapeHtml(row.source || "")}${row.hidden_versions ? ` · best of ${row.hidden_versions + 1} versions` : ""}</small></td>
      <td>${escapeHtml(row.root)} ${escapeHtml(row.timeframe)}</td>
      <td>${escapeHtml(words[row.version] || "Both sides")}</td>
      <td><strong>${row.win1 == null ? "—" : `${row.win1}%`}</strong><small>${row.trades1 ?? 0} trades${row.week_view === "tradingview" ? ` · as TradingView's Last 7 days, from ${escapeHtml(String(row.week_from || "").slice(5, 10))}` : " · with history until its next rerun"}</small></td>
      <td><strong>${row.chart_week == null ? "—" : wholeDollars(row.chart_week)}</strong><small>one ${escapeHtml(row.root)}${(row.filled_bars || []).length ? ` · bars from Yahoo ${escapeHtml(row.filled_bars.join(", "))}: trades there can differ from TradingView until its 1 minute export is imported` : ""}</small></td>
      <td><small>${versions}</small></td>
      <td>${row.win2 == null ? "—" : `${row.win2}%`}<small>${row.trades2 ?? 0} trades, ${wholeDollars(row.chart_profit2)}</small></td>
      <td>${row.win4 == null ? "—" : `${row.win4}%`}<small>${row.trades4 ?? 0} trades, ${wholeDollars(row.chart_profit4)}</small></td>
      <td>${row.average_win == null ? "—" : money(row.average_win)}</td>
      <td>${row.average_loss == null ? "—" : money(row.average_loss)}</td>
      <td>${libraryExpectancy(row) == null ? "—" : money(libraryExpectancy(row))}<small>${row.win_rate == null ? "" : `${row.win_rate}% of ${row.trades ?? 0}`}</small></td>
      <td>${row.in_week ? singleSize(accounts["50k"]) : "—"}</td>
      <td>${row.in_week ? singleSize(accounts["100k"]) : "—"}</td>
      <td>${row.in_week ? "<strong>In</strong>" : (row.data_holes || []).length ? `Not this week<small>alerts missing ${escapeHtml(row.data_holes.join(", "))}</small>` : "Not this week"}</td>
    </tr>`;
  }).join("");
  document.querySelector("#singles-empty").textContent = shown.length ? ""
    : singlesState.inWeek ? "No strategy on this instrument won 80% or more of at least 3 trades last week. Untick the box to see them all." : "No strategy on this instrument yet.";
}

// TradingView's own 1 minute bars replace the minutes filled from Yahoo while the alerts were down (owner, 2026-12-11).
function fillBarsImportRoots(rows) {
  const select = document.querySelector("#bars-import-root");
  if (!select || select.options.length) return;
  const roots = [...new Set(rows.map((row) => row.root))].sort();
  select.innerHTML = roots.map((root) => `<option value="${escapeHtml(root)}">${escapeHtml(root)}</option>`).join("");
}

document.querySelector("#bars-import").addEventListener("click", async () => {
  const status = document.querySelector("#bars-import-status");
  const file = document.querySelector("#bars-import-file").files[0];
  const root = document.querySelector("#bars-import-root").value;
  if (!file) {
    status.textContent = "Choose the CSV from TradingView's Export chart data… on the 1 minute chart.";
    return;
  }
  status.textContent = `Importing ${file.name}…`;
  try {
    const text = await file.text();
    const response = await fetch("/api/bars/import", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ root, text }) });
    const found = await response.json();
    if (!response.ok) throw new Error(found.detail || response.statusText);
    status.textContent = `${found.root}: ${found.bars} bars ${found.from} → ${found.through}; ${found.replaced} Yahoo minutes replaced, ${found.added} added, ${found.alerts_kept} alert candles kept. The strategies on those bars rerun on the next pass.`;
  } catch (error) {
    status.textContent = `Not imported: ${error.message}`;
  }
});

document.querySelector("#singles-market").addEventListener("change", (event) => {
  singlesState.market = event.target.value;
  renderSingles();
});
document.querySelector("#singles-table thead").addEventListener("click", (event) => {
  const th = event.target.closest("th[data-sort]");
  if (!th) return;
  const key = th.dataset.sort;
  if (singlesState.sort.key === key) singlesState.sort.dir = singlesState.sort.dir === "asc" ? "desc" : "asc";
  else singlesState.sort = { key, dir: SINGLES_LOW_FIRST.has(key) ? "asc" : "desc" };
  renderSingles();
});
document.querySelector("#singles-in-week").addEventListener("change", (event) => {
  singlesState.inWeek = event.target.checked;
  renderSingles();
});

// Win streaks (owner, 2026-12-06): the Weekly strategies rows on several winning trades in a row.
const streaksState = { market: "", min: 3, sort: { key: "wins", dir: "desc" } };
const STREAKS_LOW_FIRST = new Set(["title", "chart", "version", "first"]);
// A streak is shown only while its rerun reaches the newest bars: this many days behind the freshest rerun at most.
const STREAK_FRESH_DAYS = 3;
// ...and its newest winning trade is at most this many days behind those bars, so a strategy that stopped trading
// weeks ago does not sit here on an old streak.
const STREAK_LAST_WIN_DAYS = 7;

function streakDate(iso) {
  const parts = String(iso || "").split("-").map(Number);
  if (parts.length !== 3 || parts.some((n) => !Number.isFinite(n))) return "";
  const month = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][parts[1] - 1];
  return `${month} ${parts[2]} ${parts[0]}`;
}

function streakDay(stamp) {
  // The session day of a "YYYY-MM-DD HH:MM" stamp in New York time: from 6pm it is the next day.
  const match = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2})/.exec(String(stamp || ""));
  if (!match) return null;
  const day = Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  return day + (Number(match[4]) >= 18 ? 86400000 : 0);
}

function streaksValue(row, key) {
  const streak = row.streak || {};
  if (key === "wins" || key === "profit" || key === "first" || key === "days") return streak[key];
  if (key === "chart") return `${row.root} ${row.timeframe}`;
  if (key === "version") return (typeof VERSION_WORDS !== "undefined" && VERSION_WORDS[row.version]) || "Both sides";
  return row[key];
}

async function ensureStreaks() {
  ensureStreakSearch();
  await ensureSingles();
  renderStreaks();
}

// The Streak researcher (owner, 2026-12-11): each instrument's two strategies that won every trade for the most weeks
// in a row, at least 2 trades a week, from 4 weeks up, found by searching their values.
const streakSearchState = { data: null, at: 0, sort: { key: "rank", dir: "asc" } };

async function ensureStreakSearch(force = false) {
  if (!force && streakSearchState.data && Date.now() - streakSearchState.at < 30000) { renderStreakSearch(); return; }
  try {
    const response = await fetch("/api/streak-search", { cache: "no-store" });
    streakSearchState.data = await response.json();
    streakSearchState.at = Date.now();
  } catch (error) {
    document.querySelector("#streak-search-status").textContent = `The Streak researcher did not answer: ${error}`;
    return;
  }
  renderStreakSearch();
}

function streakRan(streak, filled) {
  // The dates to set in TradingView's Strategy Tester: the desk ran the script started cold on the first one.
  const first = String(streak.from || "").slice(0, 10);
  const through = String(streak.through || "").slice(0, 10);
  const yahoo = (filled || []).length ? `<small class="neg" title="${escapeHtml((filled || []).join("; "))}">includes bars filled from Yahoo: TradingView can differ</small>` : "";
  return `<strong>${escapeHtml(streakDate(first))} to ${escapeHtml(streakDate(through))}</strong><small>${streak.weeks || 0} week${streak.weeks === 1 ? "" : "s"}, started cold</small>${yahoo}`;
}

const STREAK_SEARCH_LOW_FIRST = new Set(["rank", "market", "title", "chart", "version", "changed"]);

function streakSearchValue(item, key) {
  const row = item.row;
  const streak = row.streak || {};
  const year = row.year || {};
  if (key === "rank") return item.rank;
  if (key === "market") return item.market;
  if (key === "win") return streak.recent_win;
  if (["per_week", "trades", "weeks", "profit"].includes(key)) return streak[key];
  if (key === "days") return streak.from;
  if (key === "chart") return `${row.root} ${row.timeframe}`;
  if (key === "version") return row.version || row.side;
  if (key === "changed") return Object.entries(row.changed || {}).map(([k, v]) => `${k} ${v}`).join(", ");
  if (key === "year_win") return year.win;
  return row[key];
}

function renderStreakSearch() {
  const data = streakSearchState.data || {};
  const rules = data.rules || {};
  const status = data.status || {};
  const running = status.running ? ` Searching now: ${escapeHtml(status.current || status.step || "")}.` : "";
  document.querySelector("#streak-search-status").innerHTML = data.computed_at
    ? `Found ${escapeHtml(data.computed_at)}: ${data.versions_read || 0} kept versions read, ${data.searched || 0} searched (${rules.tries_per_seed || 0} backtests each, started cold ${rules.search_weeks || 0} weeks back), ${data.improved || 0} improved by new values.${running}`
    : `The first search has not finished yet.${running}`;
  const items = [];
  Object.keys(data.markets || {}).sort().forEach((market) => {
    const found = data.markets[market];
    (found.top || []).forEach((row, index) => items.push({ market, row, rank: row.order ?? index + 1 }));
    if (!(found.top || []).length && found.best_short) items.push({ market, row: found.best_short, rank: found.best_short.order ?? 99, short: true });
  });
  sortBy(items, streakSearchState.sort, streakSearchValue);
  markSorted("#streak-search-table", streakSearchState.sort);
  document.querySelector("#streak-search-table tbody").innerHTML = items.map(({ market, row, rank, short }) => {
    const streak = row.streak || {};
    const year = row.year || {};
    const changed = Object.entries(row.changed || {}).map(([k, v]) => `${k} ${v}`).join(", ");
    return `<tr class="${short ? "muted" : ""}">
      <td>${rank}</td>
      <td><strong>${escapeHtml(market)}</strong></td>
      <td><strong>${streak.recent_win == null ? "—" : `${streak.recent_win}%`}</strong><small>${streak.recent_trades || 0} trades, ${wholeDollars(streak.recent_profit)}</small></td>
      <td>${streak.per_week || 0}</td>
      <td><strong>${streak.trades || 0}</strong><small>${streak.weeks ? "all won" : `last week ${streak.week_won ?? 0} of ${streak.week_trades ?? 0} won`}</small></td>
      <td><strong>${streak.weeks || 0}</strong><small>${short ? `none reached ${rules.min_weeks || 4}; ` : ""}ended by ${escapeHtml(streak.ended_by || "")}</small></td>
      <td>${streakRan(streak, row.filled_bars)}</td>
      <td><a href="#" class="script-link" data-streak-script="${escapeHtml(row.key)}" title="View or copy the script, with these values and its side set">${escapeHtml(row.title)}</a></td>
      <td>${escapeHtml(row.root)} ${escapeHtml(row.timeframe)}</td>
      <td>${escapeHtml(row.version || row.side)}</td>
      <td>${wholeDollars(streak.profit)}<small>one ${escapeHtml(row.root)}</small></td>
      <td><small>${escapeHtml(changed || "as kept")}</small></td>
      <td>${year.win == null ? "—" : `${year.win}%`}<small>${year.win == null ? "not run on the year" : `${year.trades || 0} trades, ${wholeDollars(year.profit)}, drawdown ${wholeDollars(year.drawdown)}`}</small></td>
    </tr>`;
  }).join("") || `<tr><td colspan="13">Nothing found yet.</td></tr>`;
}

document.querySelector("#streak-search-table thead").addEventListener("click", (event) => {
  const key = event.target.closest("th")?.dataset.sort;
  if (!key) return;
  if (streakSearchState.sort.key === key) streakSearchState.sort.dir = streakSearchState.sort.dir === "asc" ? "desc" : "asc";
  else streakSearchState.sort = { key, dir: STREAK_SEARCH_LOW_FIRST.has(key) ? "asc" : "desc" };
  renderStreakSearch();
});

document.querySelector("#streak-search-table").addEventListener("click", (event) => {
  const link = event.target.closest("[data-streak-script]");
  if (!link) return;
  event.preventDefault();
  openScriptAt(`/api/streak-search/script?key=${encodeURIComponent(link.dataset.streakScript)}`);
});
document.querySelector("#streak-search-refresh").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  try { await fetch("/api/streak-search/refresh", { method: "POST" }); } finally { button.disabled = false; }
  ensureStreakSearch(true);
});
setInterval(() => { if (state.channel === "streaks") ensureStreakSearch(true); }, 60000);

// Confluence (owner, 2026-12-14): checklists where several strategies' signals agree on a trade, found by the
// Confluence researcher and judged on the bars its search never saw.
const confluenceState = { data: null, at: 0, missing: false, market: "", sort: { key: "status", dir: "asc" },
  chartSort: { key: "market", dir: "asc" }, memberSort: { key: "market", dir: "asc" } };
const CONFLUENCE_LOW_FIRST = new Set(["market", "chart", "title", "status", "range", "name", "used", "reason", "note", "searched"]);
// Held first, then the rows still too early to say, then the ones that did not hold.
const CONFLUENCE_ORDER = { held: 0, following: 1, "not held": 2, "too few trades": 3, "could not be run": 4 };
const CONFLUENCE_WORDS = { held: "Held", following: "Too early to say", "not held": "Did not hold", "too few trades": "Too few trades", "could not be run": "Could not be run" };

async function ensureConfluence(force = false) {
  if (!force && (confluenceState.data || confluenceState.missing) && Date.now() - confluenceState.at < 30000) {
    // While the researcher is not there, the line that says so stays as it is.
    if (!confluenceState.missing) renderConfluence();
    return;
  }
  try {
    const response = await fetch("/api/confluence", { cache: "no-store" });
    confluenceState.at = Date.now();
    if (!response.ok) {
      // The page is served from disk at once; the researcher itself starts with the desk.
      confluenceState.missing = true;
      document.querySelector("#confluence-status").textContent = response.status === 404
        ? "The Confluence researcher starts at the next desk restart."
        : `The Confluence researcher answered ${response.status}.`;
      return;
    }
    confluenceState.missing = false;
    confluenceState.data = await response.json();
  } catch (error) {
    document.querySelector("#confluence-status").textContent = `The Confluence researcher did not answer: ${error}`;
    return;
  }
  renderConfluence();
}

function confluenceCount(wins, trades) {
  // Under 20 trades a percentage says more than the trades can: the count is shown.
  if (!trades) return "none yet";
  if (trades < 20) return `${wins || 0} of ${trades}`;
  return `${Math.round((1000 * (wins || 0)) / trades) / 10}%`;
}

function confluenceValue(row, key) {
  const unseen = row.unseen || {};
  const after = row.after || {};
  const found = row.found || {};
  const year = row.year || {};
  if (key === "market") return row.market;
  if (key === "chart") return `${row.root} ${row.timeframe}`;
  if (key === "title") return row.title;
  if (key === "status") return CONFLUENCE_ORDER[row.status] ?? 9;
  if (key === "unseen_win") return unseen.trades ? unseen.win : null;
  if (key === "unseen_profit") return unseen.trades ? unseen.profit : null;
  if (key === "after_win") return after.trades ? after.win : null;
  if (key === "recent") return (unseen.last14 || {}).trades ?? null;
  if (key === "line") return row.line;
  if (key === "loss") return unseen.biggest_loss;
  if (key === "found_win") return found.win;
  if (key === "year_win") return year.win;
  if (key === "chance") return (row.chance || {}).as_good ?? null;
  if (key === "range") return row.unseen_from;
  return row[key];
}

function confluenceChance(chance) {
  if (!chance) return "—";
  const beat = chance.runs - chance.as_good;
  return chance.beats
    ? `<strong>beat ${beat} of ${chance.runs}</strong><small>shuffled days passed ${chance.passed_middle} combinations, at most ${chance.passed_most}</small>`
    : `<strong>no better than shuffled days</strong><small>${chance.as_good} of ${chance.runs} shuffled searches did as well; their best rows won ${chance.shuffled_top_win ?? "—"}% on the 90 days, these ${chance.top_win ?? "—"}%</small>`;
}

function renderConfluence() {
  const data = confluenceState.data || {};
  const status = data.status || {};
  const record = data.record || {};
  const rules = data.rules || {};
  const running = status.running ? ` Working now: ${escapeHtml(status.current || status.step || "")} (${status.done || 0} of ${status.total || 0} charts).` : "";
  document.querySelector("#confluence-status").innerHTML = data.computed_at
    ? `As of ${escapeHtml(data.computed_at)}: ${(data.rows || []).length} checklists on the page, ${record.held || 0} held on unseen bars, ${record.following || 0} too early to say. ${record.listed || 0} listed in all; ${record["not held"] || 0} did not hold and ${record["too few trades"] || 0} had too few trades${record["could not be run"] ? `, ${record["could not be run"]} could not be run` : ""}. Held takes ${rules.held_trades || 10} unseen trades.${running}`
    : `The first pass has not finished yet.${running}`;
  const select = document.querySelector("#confluence-market");
  const markets = [...new Set((data.pools || []).map((block) => block.market).concat((data.rows || []).map((row) => row.market)))].sort();
  const options = `<option value="">All instruments</option>${markets.map((name) => `<option value="${escapeHtml(name)}">${escapeHtml(name)}</option>`).join("")}`;
  if (select.dataset.options !== options) {
    select.innerHTML = options;
    select.dataset.options = options;
    select.value = confluenceState.market;
  }
  const wanted = (item) => !confluenceState.market || item.market === confluenceState.market;

  const rows = (data.rows || []).filter(wanted);
  sortBy(rows, confluenceState.sort, confluenceValue);
  if (confluenceState.sort.key === "status") {
    // Inside each verdict the owner's order: the win rate first, then more trades.
    rows.sort((left, right) => (confluenceValue(left, "status") - confluenceValue(right, "status")) * (confluenceState.sort.dir === "asc" ? 1 : -1)
      || ((right.unseen || {}).win ?? -1) - ((left.unseen || {}).win ?? -1)
      || ((right.unseen || {}).trades || 0) - ((left.unseen || {}).trades || 0));
  }
  markSorted("#confluence-table", confluenceState.sort);
  document.querySelector("#confluence-table tbody").innerHTML = rows.map((row) => {
    const unseen = row.unseen || {};
    const after = row.after || {};
    const found = row.found || {};
    const year = row.year || {};
    const every = row.every_bar || {};
    const members = (row.members || []).map((member) => `${escapeHtml(member.name)}${member.standing ? " (a standing state)" : ""}`).join("<br>");
    const closed = row.status === "not held" || row.status === "too few trades" || row.status === "could not be run";
    const need = row.status === "following"
      ? `${unseen.trades || 0} of the ${rules.held_trades || 10} trades it takes`
      : `sure of ${unseen.sure ?? "—"}%, the line is ${row.line ?? "—"}% plus ${rules.held_margin || 10}`;
    const flags = [
      row.goal ? "meets the 80% goal" : "",
      row.guessed_too_many ? "too many trades ended on a bar that touched both the stop and the target" : "",
      unseen.holed ? `${unseen.holed} trade${unseen.holed === 1 ? "" : "s"} open across a hole in the bars left out` : "",
      row.screen_matches === false ? `engine and desk replay differ: ${escapeHtml(row.differs || "")}` : "",
      row.error ? `could not be run: ${escapeHtml(row.error)}` : "",
    ].filter(Boolean).join("; ");
    const start = String(row.unseen_from || "").slice(0, 10);
    const clean = String(row.clean_from || "").slice(0, 16);
    return `<tr class="${closed ? "blend-breached" : ""}">
      <td><strong>${escapeHtml(row.market)}</strong></td>
      <td>${escapeHtml(row.root)} ${escapeHtml(row.timeframe)}</td>
      <td><a href="#" class="script-link" data-confluence-script="${escapeHtml(row.key)}" title="View or copy the script, exactly as the desk ran it"><strong>any ${row.need} of ${row.of}</strong> within ${row.window} bar${row.window === 1 ? "" : "s"}</a><small>${members}</small><small>stop ${wholeDollars(row.stop)}, target ${wholeDollars(row.target)}</small></td>
      <td><strong>${escapeHtml(CONFLUENCE_WORDS[row.status] || row.status || "")}</strong><small>${escapeHtml(need)}</small>${flags ? `<small>${flags}</small>` : ""}</td>
      <td><strong>${confluenceCount(unseen.wins, unseen.trades)}</strong><small>${unseen.trades || 0} trades from ${escapeHtml(clean)}</small></td>
      <td>${unseen.trades ? wholeDollars(unseen.profit) : "—"}<small>${unseen.trades ? `drawdown ${wholeDollars(unseen.drawdown)}` : ""}</small></td>
      <td>${confluenceCount(after.wins, after.trades)}<small>${after.trades ? wholeDollars(after.profit) : `listed ${escapeHtml(String(row.found_at || "").slice(0, 10))}`}</small></td>
      <td>${confluenceCount((unseen.last14 || {}).wins, (unseen.last14 || {}).trades)}<small>last 7 days: ${confluenceCount((unseen.last7 || {}).wins, (unseen.last7 || {}).trades)}</small></td>
      <td>${row.line ?? "—"}%<small>break-even ${row.break_even ?? "—"}%; every bar ${every.win ?? "—"}%, ${wholeDollars(every.per_trade)} a trade</small></td>
      <td>${unseen.trades ? `${wholeDollars(unseen.average_win)} / ${wholeDollars(unseen.average_loss)}` : "—"}<small>${unseen.trades ? `biggest loss ${wholeDollars(unseen.biggest_loss)}; ${unseen.day_closes || 0} closed at 16:00` : ""}</small></td>
      <td>${found.win ?? "—"}%<small>${found.trades || 0} trades, ${wholeDollars(found.profit)}</small></td>
      <td>${year.win ?? "—"}%<small>${year.trades || 0} trades, ${wholeDollars(year.profit)}, drawdown ${wholeDollars(year.drawdown)}</small></td>
      <td>${confluenceChance(row.chance)}</td>
      <td><strong>from ${escapeHtml(streakDate(start))}</strong><small>${row.bars || 0} bars, started cold${row.too_long ? "; may be more than a TradingView chart holds" : ""}</small></td>
    </tr>`;
  }).join("") || `<tr><td colspan="14">${data.computed_at ? "No checklist is listed on this instrument." : "Nothing found yet."}</td></tr>`;

  const charts = (data.pools || []).filter(wanted);
  sortBy(charts, confluenceState.chartSort, (block, key) => {
    if (key === "chart") return `${block.root} ${block.timeframe}`;
    if (key === "searched") return block.searched_at;
    if (key === "members") return (block.members || []).length;
    if (key === "chance") return (block.chance || {}).as_good ?? null;
    return block[key];
  });
  markSorted("#confluence-charts", confluenceState.chartSort);
  document.querySelector("#confluence-charts tbody").innerHTML = charts.map((block) => `<tr>
      <td><strong>${escapeHtml(block.market)}</strong></td>
      <td>${escapeHtml(block.root)} ${escapeHtml(block.timeframe)}</td>
      <td>${escapeHtml(String(block.searched_at || "").slice(0, 16))}<small>90 days from ${escapeHtml(String(block.find_first || block.find_from || "").slice(0, 10))} to ${escapeHtml(String(block.find_last || "").slice(0, 10))}</small></td>
      <td>${(block.members || []).length}<small>${(block.left_out || []).length} left out</small></td>
      <td>${Number(block.tried || 0).toLocaleString("en-US")}</td>
      <td>${Number(block.passed || 0).toLocaleString("en-US")}<small>${block.sets_passed || 0} sets of strategies</small></td>
      <td>${block.distinct || 0}</td>
      <td>${confluenceChance(block.chance)}</td>
      <td>${escapeHtml(block.note || "")}</td>
    </tr>`).join("") || `<tr><td colspan="9">No chart searched yet.</td></tr>`;

  const members = [];
  charts.forEach((block) => {
    (block.members || []).forEach((member) => {
      const mine = (block.pairs || []).filter((pair) => pair.a === member.name || pair.b === member.name);
      const partners = mine.filter((pair) => pair.agrees).map((pair) => (pair.a === member.name ? pair.b : pair.a));
      const against = mine.filter((pair) => pair.opposite > pair.same).length;
      members.push({ ...member, market: block.market, root: block.root, timeframe: block.timeframe, used: "Yes", partners, against, pairs: partners.length });
    });
    (block.left_out || []).forEach((left) => members.push({ ...left, market: block.market, root: block.root, timeframe: block.timeframe, used: "Left out" }));
  });
  sortBy(members, confluenceState.memberSort, (item, key) => (key === "chart" ? `${item.root} ${item.timeframe}` : item[key]));
  markSorted("#confluence-members", confluenceState.memberSort);
  document.querySelector("#confluence-members tbody").innerHTML = members.map((item) => `<tr class="${item.used === "Yes" ? "" : "blend-breached"}">
      <td><strong>${escapeHtml(item.market)}</strong></td>
      <td>${escapeHtml(item.root)} ${escapeHtml(item.timeframe)}</td>
      <td>${escapeHtml(item.name)}</td>
      <td>${item.used}</td>
      <td>${item.signals ?? "—"}</td>
      <td>${item.recall == null ? "—" : `${item.recall}%`}</td>
      <td>${item.per_trade ?? "—"}${item.standing ? "<small>a standing state, not a trigger</small>" : ""}</td>
      <td>${item.partners ? (item.partners.length ? item.partners.map(escapeHtml).join("<br>") : "none") : "—"}${item.against ? `<small>${item.against} signal the opposite way</small>` : ""}</td>
      <td>${escapeHtml(item.reason || (item.caught_up ? `cold start caught up ${String(item.caught_up).slice(0, 16)}; tuned through ${String(item.tuned_through || "").slice(0, 10)}` : ""))}</td>
    </tr>`).join("") || `<tr><td colspan="9">No strategy read yet.</td></tr>`;
}

function confluenceSortClick(table, holder) {
  document.querySelector(`${table} thead`).addEventListener("click", (event) => {
    const key = event.target.closest("th")?.dataset.sort;
    if (!key) return;
    const sort = confluenceState[holder];
    if (sort.key === key) sort.dir = sort.dir === "asc" ? "desc" : "asc";
    else confluenceState[holder] = { key, dir: CONFLUENCE_LOW_FIRST.has(key) ? "asc" : "desc" };
    renderConfluence();
  });
}
confluenceSortClick("#confluence-table", "sort");
confluenceSortClick("#confluence-charts", "chartSort");
confluenceSortClick("#confluence-members", "memberSort");

document.querySelector("#confluence-table").addEventListener("click", (event) => {
  const link = event.target.closest("[data-confluence-script]");
  if (!link) return;
  event.preventDefault();
  openScriptAt(`/api/confluence/script?key=${encodeURIComponent(link.dataset.confluenceScript)}`);
});
document.querySelector("#confluence-market").addEventListener("change", (event) => {
  confluenceState.market = event.target.value;
  renderConfluence();
});
document.querySelector("#confluence-refresh").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  try { await fetch("/api/confluence/refresh", { method: "POST" }); } finally { button.disabled = false; }
  ensureConfluence(true);
});
setInterval(() => { if (state.channel === "confluence") ensureConfluence(true); }, 60000);

function renderStreaks() {
  const data = blendsState.data || {};
  const days = (data.strategies || []).map((row) => streakDay(row.through)).filter((day) => day != null);
  const newest = days.length ? Math.max(...days) : null;
  // Only streaks still running to today: unbroken (a loss resets wins to 0) and on a rerun that reaches the newest bars.
  const rows = (data.strategies || []).filter((row) => (row.streak || {}).wins >= streaksState.min
    && newest != null && streakDay(row.through) != null && newest - streakDay(row.through) <= STREAK_FRESH_DAYS * 86400000
    && streakDay(`${(row.streak || {}).last} 00:00`) != null && newest - streakDay(`${row.streak.last} 00:00`) <= STREAK_LAST_WIN_DAYS * 86400000);
  const select = document.querySelector("#streaks-market");
  const counts = {};
  rows.forEach((row) => { const market = row.market || row.root; counts[market] = (counts[market] || 0) + 1; });
  const markets = Object.keys(counts).sort();
  const options = `<option value="">All instruments (${rows.length})</option>` + markets.map((market) => `<option value="${escapeHtml(market)}">${escapeHtml(market)} (${counts[market]})</option>`).join("");
  if (select.dataset.options !== options) {
    select.innerHTML = options;
    select.dataset.options = options;
    select.value = markets.includes(streaksState.market) ? streaksState.market : "";
  }
  document.querySelector("#streaks-min").value = String(streaksState.min);
  const shown = rows.filter((row) => !streaksState.market || (row.market || row.root) === streaksState.market);
  sortBy(shown, streaksState.sort, streaksValue);
  markSorted("#streaks-table", streaksState.sort);
  const measured = (data.strategies || []).filter((row) => row.streak).length;
  document.querySelector("#streaks-status").textContent = data.computed_at
    ? (measured ? `Computed ${data.computed_at}: ${rows.length} of ${(data.strategies || []).length} Weekly strategies have won ${streaksState.min} or more trades in a row, unbroken to their latest bars.` : `Computed ${data.computed_at}, before the desk measured streaks. They show after the Blend researcher's next run.`)
    : "The first run has not finished yet.";
  const words = typeof VERSION_WORDS !== "undefined" ? VERSION_WORDS : {};
  document.querySelector("#streaks-table tbody").innerHTML = shown.map((row) => {
    const streak = row.streak || {};
    return `<tr>
      <td><strong>${streak.wins}</strong></td>
      <td><a href="#" class="script-link" data-blend-script="${escapeHtml(row.key)}" title="View or copy the script, with its version set">${escapeHtml(row.title)}</a></td>
      <td>${escapeHtml(row.root)} ${escapeHtml(row.timeframe)}</td>
      <td>${escapeHtml(words[row.version] || "Both sides")}</td>
      <td><strong>${wholeDollars(streak.profit)}</strong><small>one ${escapeHtml(row.root)}</small></td>
      <td><strong>${escapeHtml(streakDate(streak.first))}</strong></td>
      <td>${streak.days ?? 0}</td>
      <td>${row.win1 == null ? "—" : `${row.win1}%`}<small>${row.trades1 ?? 0} trades</small></td>
    </tr>`;
  }).join("");
  document.querySelector("#streaks-empty").textContent = shown.length ? "" : `No Weekly strategy here has won ${streaksState.min} or more trades in a row.`;
}

document.querySelector("#streaks-market").addEventListener("change", (event) => {
  streaksState.market = event.target.value;
  renderStreaks();
});
document.querySelector("#streaks-min").addEventListener("change", (event) => {
  streaksState.min = Number(event.target.value) || 3;
  renderStreaks();
});
document.querySelector("#streaks-table thead").addEventListener("click", (event) => {
  const key = event.target.closest("th")?.dataset.sort;
  if (!key) return;
  if (streaksState.sort.key === key) streaksState.sort.dir = streaksState.sort.dir === "asc" ? "desc" : "asc";
  else streaksState.sort = { key, dir: STREAKS_LOW_FIRST.has(key) ? "asc" : "desc" };
  renderStreaks();
});



// ===== The TradingView alert light (owner, 2026-12-10) =====
// Green while a price alert arrived in the last three minutes, red after that while the market is open, gray while it
// is closed. The panel shows the desk's newest public address; the full alert link (it holds the webhook token) only
// comes back to a page opened on the desk's own computer.
async function refreshAlertLight() {
  const box = document.querySelector("#alert-light");
  if (!box) return;
  let data;
  try {
    const response = await fetch("/api/alert-status", { cache: "no-store" });
    if (!response.ok) throw new Error(String(response.status));
    data = await response.json();
  } catch (error) {
    box.dataset.state = "unknown";
    document.querySelector("#alert-light-text").textContent = "Alerts: no answer";
    return;
  }
  const minutes = data.age_seconds == null ? null : Math.floor(data.age_seconds / 60);
  const ago = data.age_seconds == null ? "never" : data.age_seconds < 60 ? `${data.age_seconds}s ago` : minutes < 120 ? `${minutes} min ago` : `${Math.floor(minutes / 60)} h ago`;
  box.dataset.state = data.state;
  const quiet = data.quiet_markets || [];
  document.querySelector("#alert-light-text").textContent =
    data.state === "green" ? "Alerts live" : data.state === "red" ? (quiet.length && data.age_seconds != null && data.age_seconds <= data.limit_seconds ? `No alerts: ${quiet.join(", ")}` : `No alerts · ${ago}`) : "Market closed";
  const lines = [
    `<p><strong>${data.state === "green" ? "Price alerts are arriving." : data.state === "red" ? "No price alert for more than three minutes while the market is open." : "The market is closed; alerts resume at the open."}</strong> Last alert: ${escapeHtml(data.last_alert_et || "none")} ET (${escapeHtml(ago)}).</p>`,
    `<p>The desk's address now:</p><code>${escapeHtml(data.address || "No address yet")}</code>`,
  ];
  if ((data.markets || []).length) {
    lines.push(`<p>Each market's newest alert candle:</p><p>${data.markets.map((m) => {
      const late = m.age_seconds > data.limit_seconds;
      return `<span style="color:${late ? "var(--red)" : "var(--green)"}">${escapeHtml(m.root)} ${escapeHtml(m.last_et.slice(5))}</span>`;
    }).join(" · ")}</p>`);
  }
  if (data.price_alert_url) {
    lines.push(`<p>TradingView price alert webhook (paste into each alert's Webhook URL):</p><code>${escapeHtml(data.price_alert_url)}</code>`);
    lines.push(`<button type="button" class="ghost" data-copy-alert="${escapeHtml(data.price_alert_url)}">Copy alert link</button>`);
    if (data.trade_alert_url) lines.push(`<p>Trade tracking webhook (sends no orders):</p><code>${escapeHtml(data.trade_alert_url)}</code>`);
  } else {
    lines.push(`<p>The full alert link holds the webhook token, so it is only shown when the desk is opened on its own computer.</p>`);
  }
  lines.push(`<p><small>A free Cloudflare quick tunnel gets a new address each time it restarts. When the light turns red, check that the alerts use the address above.</small></p>`);
  document.querySelector("#alert-light-detail").innerHTML = lines.join("");
}

document.querySelector("#alert-light-button")?.addEventListener("click", (event) => {
  const detail = document.querySelector("#alert-light-detail");
  const open = detail.hidden;
  detail.hidden = !open;
  event.currentTarget.setAttribute("aria-expanded", String(open));
});
document.querySelector("#alert-light-detail")?.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-copy-alert]");
  if (!button) return;
  try { await navigator.clipboard.writeText(button.dataset.copyAlert); button.textContent = "Copied"; } catch (error) { button.textContent = "Select the link above and copy it"; }
});
refreshAlertLight();
setInterval(refreshAlertLight, 15000);


// ===== Market news (owner, 2026-12-10) =====
const newsState = { data: null, loading: false, at: 0, min: 0, market: "" };

async function ensureNews(force = false) {
  if (newsState.loading || (!force && Date.now() - newsState.at < 30000 && newsState.data)) { renderNews(); return; }
  newsState.loading = true;
  try {
    const response = await fetch("/api/news", { cache: "no-store" });
    newsState.data = await response.json();
    newsState.at = Date.now();
  } catch (error) {
    document.querySelector("#news-status").textContent = `The news feed did not answer: ${error}`;
  } finally {
    newsState.loading = false;
  }
  renderNews();
}

function newsTime(epoch) {
  if (!epoch) return "—";
  return new Date(epoch * 1000).toLocaleString("en-US", { timeZone: "America/New_York", weekday: "short", hour: "2-digit", minute: "2-digit", hour12: false });
}

function newsMove(moves, root) {
  const row = (moves || {})[root];
  if (!row) return "—";
  return ["5", "15", "30"].filter((k) => row[k]).map((k) => {
    const m = row[k];
    const big = m.x != null && m.x >= 3;
    return `<span class="${m.points >= 0 ? "pos" : "neg"}"${big ? ' style="font-weight:700"' : ""}>${m.points >= 0 ? "+" : ""}${m.points}</span><small>${k}m${m.x != null ? ` ${m.x}x` : ""}</small>`;
  }).join(" ");
}

function renderNews() {
  const data = newsState.data;
  if (!data) return;
  const status = document.querySelector("#news-status");
  const errors = (data.errors || []).map((e) => e.name).filter(Boolean);
  status.textContent = `${data.polled_at ? `Checked ${newsTime(data.polled_at)} ET.` : "The first check has not run yet."} Sources: ${(data.sources || []).join(", ")}.${errors.length ? ` Not answering right now: ${errors.join(", ")}.` : ""} A story at ${data.alert_score}/10 or more, a 5-minute move ${data.big_move} times normal, and the 15 minutes before a high-impact US event are posted to headquarters and emailed (Notifications page, Market news and big moves).`;
  const now = Date.now() / 1000;
  document.querySelector("#news-calendar tbody").innerHTML = (data.calendar || []).map((e) => `<tr class="${e.time < now ? "muted" : ""}">
      <td>${escapeHtml(newsTime(e.time))}</td><td>${e.impact === "High" ? "<strong>High</strong>" : "Medium"}</td><td>${escapeHtml(e.title)}</td>
      <td>${escapeHtml(e.forecast || "—")}</td><td>${escapeHtml(e.previous || "—")}</td><td>${escapeHtml(e.actual || "—")}</td></tr>`).join("")
    || `<tr><td colspan="6">No US event this week yet.</td></tr>`;
  document.querySelector("#news-moves tbody").innerHTML = (data.moves || []).map((m) => `<tr>
      <td>${escapeHtml(newsTime(m.start))}</td><td>${escapeHtml(m.root)}</td>
      <td class="${m.points >= 0 ? "pos" : "neg"}"><strong>${m.points >= 0 ? "+" : ""}${m.points}</strong> <small>${m.x}x normal</small></td>
      <td><small>${(m.stories || []).map((s) => `${escapeHtml(s.title)} (${escapeHtml((s.sources || []).join(", "))})`).join("<br>") || "No story in the 15 minutes before it"}</small></td></tr>`).join("")
    || `<tr><td colspan="4">No 5-minute move ${data.big_move} times its normal size in the last three days.</td></tr>`;
  document.querySelector("#news-topics tbody").innerHTML = (data.topics || []).map((r) => `<tr><td>${escapeHtml(r.topic)}</td><td>${r.stories}</td><td><strong>${r.average_x}x</strong></td><td>${r.max_x}x</td></tr>`).join("")
    || `<tr><td colspan="4">Not enough stories with candles after them yet.</td></tr>`;
  const min = Number(document.querySelector("#news-min")?.value || 0);
  const market = document.querySelector("#news-market")?.value || "";
  const stories = (data.stories || []).filter((s) => (s.score || 0) >= min && (!market || (s.markets || []).includes(market)));
  document.querySelector("#news-table tbody").innerHTML = stories.map((s) => `<tr>
      <td>${escapeHtml(newsTime(s.first))}</td>
      <td><strong class="${s.score >= data.alert_score ? "neg" : ""}">${s.score}</strong></td>
      <td>${s.link ? `<a href="${escapeHtml(s.link)}" target="_blank" rel="noopener noreferrer">${escapeHtml(s.title)}</a>` : escapeHtml(s.title)}<small>${escapeHtml((s.topics || []).join(", "))}${s.urgent ? " · urgent" : ""}</small></td>
      <td><small>${escapeHtml((s.sources || []).join(", "))}</small></td>
      <td>${escapeHtml((s.markets || []).join(" "))}</td>
      <td>${newsMove(s.moves, "NQ")}</td><td>${newsMove(s.moves, "ES")}</td><td>${newsMove(s.moves, "GC")}</td></tr>`).join("")
    || `<tr><td colspan="8">No story at this score yet.</td></tr>`;
}

document.querySelector("#news-min")?.addEventListener("change", renderNews);
document.querySelector("#news-market")?.addEventListener("change", renderNews);
document.querySelector("#news-refresh")?.addEventListener("click", () => ensureNews(true));
setInterval(() => { if (state.channel === "news") ensureNews(); }, 60000);
