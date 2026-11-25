"""Build the HTML report from final_results.json and hindsight_1.0.json."""
import html
import json
import sys

data = json.load(open("final_results.json"))
hind = json.load(open("hindsight_1.0.json"))
meta = data["meta"]


def money(v, plus=False):
    v = float(v or 0)
    s = f"${abs(v):,.0f}"
    if v < 0:
        return f'<span class="neg">-{s}</span>'
    return ("+" + s) if plus else s


def pct(v):
    return f"{float(v or 0):g}%"


def outcome(t, target):
    parts = []
    if target:
        parts.append(f"{pct(t.get('passed', 0))} pass")
    else:
        parts.append(f"{pct(t.get('kept', 0))} still trading")
    parts.append(f"<b>{pct(t.get('breached', 0))} breach</b>")
    if t.get("stopped"):
        parts.append(f"{pct(t['stopped'])} stopped at the stop line")
    if target and t.get("open"):
        parts.append(f"{pct(t['open'])} still open after a year")
    return ", ".join(parts)


def days(t):
    d = t.get("median_days_pass")
    return f"{d:.0f} days" if d else "-"


TEXT = {
    "eval": {
        "rule": "Pass: +$6,000 before the account falls $3,500 below its highest point. Counted the strict way: the highest point includes open profit, and the lowest point has every open trade at its worst price.",
        "ladder": "Size rule: trade the full size while the account is at least $1,750 above its floor at the start of the day. Between $800 and $1,750 above, trade one micro of each. Under $800 above, stop trading the account.",
    },
    "fifty": {
        "rule": "No target. The floor sits $2,000 under the account's highest point and stops rising at $52,600 (reached when the account has been up $4,600). Counted the same strict way.",
        "ladder": "Size rule: one micro of each while the account is at least $500 above its floor at the start of the day; under that, stop trading the account. Once the floor has locked at $52,600 and the account is $4,000 above it, trade 2 / 2 / 2 / 3; at $6,000 above it, 3 / 3 / 3 / 4.",
    },
}


def plan_table(rows):
    body = "".join(
        f"<tr><td>{html.escape(r['name'])}</td><td>{r['chart']}</td><td>{r['order']}</td><td><b>{r['micros']}</b></td><td>{money(r['usual_loss'])}</td>"
        f"<td>{r['trades']}</td><td>{money(r['year_profit'])}</td></tr>" for r in rows)
    return ("<div class='wrap'><table><tr><th>Strategy</th><th>Signals from this chart</th><th>Orders on</th><th>Micros a trade</th><th>Usual loss a trade</th>"
            f"<th>Trades in the year</th><th>Year profit at this size</th></tr>{body}</table></div>")


def account(key):
    a = data["accounts"][key]
    target = a["rule"].get("target") is not None
    m = a["measure"]
    out = [f"<h2>{html.escape(a['label'])}</h2><p class='muted'>{TEXT[key]['rule']}</p>", plan_table(a["plan"]), f"<p><b>{TEXT[key]['ladder']}</b></p>"]
    facts = [("Year profit at the starting size", money(m["profit"])),
             ("Deepest fall from a high during the year", f"{money(m['fall'])} of the {money(a['rule']['dd'])} allowed"),
             ("Worst single day", money(m["worst_day"])),
             ("Longest wait for a new high", f"{m['longest_wait_days']} days")]
    if target:
        facts.append(("Typical time to pass in the backtest", f"{days(m['every_start'])}; 9 in 10 reshuffled years within {m['resampled'].get('p90_days_pass') or 0:.0f} days"))
    else:
        facts.append(("Typical year-end profit in reshuffled years", f"{money(m['resampled'].get('median_end'))} held at one micro each, {money(m['ladder'].get('median_end'))} with the size rule"))
    out.append("<table class='kv'>" + "".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in facts) + "</table>")
    scen = [(f"The real year, started on each of its {m['every_start']['n']} session days", m["every_start"], m["ladder_every_start"]),
            (f"{meta['paths']:,} reshuffled years", m["resampled"], m["ladder"]),
            ("Reshuffled years with half the profit", m["resampled_half_edge"], m["ladder_half_edge"]),
            ("Reshuffled years with a third of the profit", m["resampled_third_edge"], m["ladder_third_edge"]),
            ("Reshuffled years with no profit at all", m["resampled_no_edge"], m["ladder_no_edge"])]
    body = "".join(f"<tr><td>{k}</td><td>{outcome(x, target)}</td><td>{outcome(y, target)}</td></tr>" for k, x, y in scen)
    out.append("<h3>How it held up</h3><div class='wrap'><table class='scen'><tr><th>Test</th><th>Held at the starting size</th><th>With the size rule</th></tr>" + body + "</table></div>"
               f"<p class='muted'>If the floor only moves at the end of each day instead of during it, the real year gives: {outcome(m['every_start_eod'], target)}.</p>")
    head = "<tr><th>Micros (same order as above)</th><th>Usual loss a trade</th><th>Year profit</th><th>Deepest fall</th><th>Real year, every start</th>" + ("<th>Typical days to pass</th>" if target else "") + "<th>Reshuffled, half the profit</th></tr>"
    body = ""
    for d in a["dial"]:
        mark = " class='pick'" if d.get("chosen") else ""
        body += (f"<tr{mark}><td>{' / '.join(str(x) for x in d['micros'])}</td><td>{money(d['R'])}</td><td>{money(d['profit'])}</td><td>{money(d['fall'])}</td>"
                 f"<td>{outcome(d['every_start'], target)}</td>" + (f"<td>{days(d['every_start'])}</td>" if target else "") + f"<td>{outcome(d['resampled_half_edge'], target)}</td></tr>")
    out.append("<h3>Size against risk, held at one size</h3><p class='muted'>The same four strategies smaller and larger. The highlighted row is the starting size above.</p>"
               f"<div class='wrap'><table class='scen'>{head}{body}</table></div>")
    body = "".join(f"<tr><td>${c['c']:g} a side</td><td>{money(c['profit'])}</td><td>{money(c['fall'])}</td><td>{outcome(c['every_start'], target)}</td>" + (f"<td>{days(c['every_start'])}</td>" if target else "") + "</tr>" for c in a["commission"])
    out.append("<h3>If the commission on a micro is different</h3>"
               f"<table class='scen'><tr><th>Commission</th><th>Year profit</th><th>Deepest fall</th><th>Real year, every start</th>" + ("<th>Typical days to pass</th>" if target else "") + f"</tr>{body}</table>")
    names = [r["name"] for r in a["plan"]]
    short = [f"{r['order']} ({r['chart']})" for r in a["plan"]]
    head = "<tr><th>Week of</th>" + "".join(f"<th>{html.escape(n)}</th>" for n in short) + "<th>Week</th><th>Running total</th><th>Least room above the floor</th></tr>"
    body = ""
    for w in a["weekly"]:
        cls = " class='bad'" if w["room"] <= 0 else ""
        body += f"<tr><td>{w['week']}</td>" + "".join(f"<td>{money(w['by'].get(n, 0), True) if w['by'].get(n, 0) else '-'}</td>" for n in names) + f"<td><b>{money(w['total'], True)}</b></td><td>{money(w['cumulative'])}</td><td{cls}>{money(w['room'])}</td></tr>"
    out.append(f"<h3>Week by week at the starting size, started on the first day</h3><div class='wrap'><table>{head}{body}</table></div>")
    return "\n".join(out)


rows = ""
for fold in ("picked on first half, tested on second", "picked on second half, tested on first"):
    for acct in ("100k evaluation", "50k"):
        for margin in (0.35, 0.5, 0.65):
            h = hind.get(f"{fold}|{acct}|{margin}|3")
            if not h:
                continue
            rows += (f"<tr><td>{fold.capitalize()}</td><td>{acct}</td><td>under {margin:.0%} of the allowed drawdown</td><td>{h['n']}</td><td>{100 * h['made_money']:.0f}%</td>"
                     f"<td>{100 * h['breach_any']:.0f}%</td><td>{h['breach_rate']:.1f}%</td><td>x{h['ratio_median']:.2f} (9 in 10 under x{h['ratio_p90']:.2f})</td><td>{100 * h['profit_kept']:.0f}%</td></tr>")

rule_rows = ""
for r in json.load(open("hindsight_rule.json")):
    rule_rows += (f"<tr><td>{r['fold'].capitalize()}</td><td>{r['account']}</td><td>{r['picks']} blends, {r['starts']} start days each</td>"
                  f"<td>{r.get('fixed_breached', 0):g}% breached (worst blend {r.get('fixed_worst_breach', 0):g}%)</td>"
                  f"<td><b>{r.get('rule_breached', 0):g}% breached</b> (worst blend {r.get('rule_worst_breach', 0):g}%)</td><td>{r.get('rule_stopped', 0):g}%</td></tr>")

NOTES = [
    f"Data: the desk's last year of bars ({meta['from']} to {meta['through']}), every filed strategy rerun on that same year, plus the NQ 15m script you pasted (with Point Value 20). {meta['strategies']} strategies, 17,565 blends and sizes compared.",
    "Micro contracts: a full-size result is counted a tenth as large per micro, with $1.00 a side commission per micro and the scripts' one tick of slippage. The commission table shows other rates; check your statement.",
    "Signals come from the full-size chart (ES, GC, YM, NQ on 15 minutes) and the orders go to the micro (MES, MGC, MYM, MNQ). These scripts read volume, and a micro's volume is different, so the same script on a micro chart will not take the same trades. That was not tested.",
    "The drawdown is counted the strictest way I could: the floor follows the highest point including open profit, every open trade is at its worst price at once, and inside each 15 minutes the high is taken before the low.",
    "Every start day gets a full year: a start late in the year runs on into the beginning of the same year.",
    "A reshuffled year is built from blocks of 20 session days in a row drawn at random from the last year, so losing stretches stay together but come in a different order and can repeat. Half the profit means the same swings with half the gain.",
    "The blend was chosen because it did best on these tests, so its backtest numbers flatter it. The half-year check below is the guide to how much: blends picked the same way kept roughly a quarter to a half of their profit on the half they were not picked on.",
    "With the stop line no reshuffled year breached, because no single day in the last year lost as much as the room the rule keeps. A day worse than any in the last year could still do it. A stopped account is not breached: it keeps its balance and waits for your decision.",
    "Not covered: a daily loss limit, consistency rules, contract limits, and the difference between live fills and a backtest. ES and YM held a few trades past 5 p.m. New York in the year (2 and 6); set the platform to flatten before your firm's cutoff.",
]
page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Account Blend Plan</title>
<style>
:root{{--bg:#fff;--fg:#1d1d1f;--muted:#5f6368;--line:#dadce0;--bad:#fde8e8;--pick:#e8f0fe;--neg:#b42318}}
@media (prefers-color-scheme:dark){{:root{{--bg:#151515;--fg:#eee;--muted:#aaa;--line:#333;--bad:#4a1f1f;--pick:#1f2f4a;--neg:#ff8a80}}}}
body{{background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,sans-serif;margin:0 auto;padding:16px;max-width:1150px}}
h1{{font-size:22px;margin-bottom:4px}} h2{{font-size:18px;margin-top:34px;border-top:1px solid var(--line);padding-top:18px}} h3{{font-size:15px;margin-top:22px}}
.muted{{color:var(--muted)}} table{{border-collapse:collapse;width:100%;margin:8px 0;font-variant-numeric:tabular-nums}}
td,th{{border-bottom:1px solid var(--line);padding:5px 8px;text-align:right;vertical-align:top}} td:first-child,th:first-child{{text-align:left}}
table.kv td{{text-align:left}} table.kv td:first-child{{width:42%;color:var(--muted)}} table.scen td,table.scen th{{text-align:left}}
.bad{{background:var(--bad)}} .pick{{background:var(--pick);font-weight:600}} .neg{{color:var(--neg)}} .wrap{{overflow-x:auto}} li{{margin:5px 0}}
</style></head><body>
<h1>One blend for both accounts</h1>
<p>Four strategies, one per market, on micro contracts: ES 15m Smart Trail + POC Delta Combined, GC 15m EMA VWMA Cross, YM 15m Smart Trail + POC Delta Combined, and your NQ 15m BOS 17k Redesign 1.
On the last year neither account was breached from any start day. The 100k evaluation passed from every start day, typically in about four months. The numbers below also show what happens if the strategies make half or a third as much as they did.</p>
{account('eval')}
{account('fifty')}
<h2>Picked on one half of the year, checked on the other</h2>
<p class="muted">Blends were picked on half the year only (the most profitable whose deepest fall stayed under a share of the allowed drawdown), then measured on the half they had not seen. The plan above sits at 47% of the allowed drawdown on the evaluation and 39% on the 50k.</p>
<div class="wrap"><table class="scen"><tr><th>Check</th><th>Account</th><th>Picked half: deepest fall</th><th>Blends picked</th><th>Made money on the other half</th><th>Fell past the limit on the other half</th><th>Breached, counted over every start day</th><th>Deepest fall, other half against picked half</th><th>Profit kept</th></tr>{rows}</table></div>
<h3>The size rule on days it was not set on</h3>
<p class="muted">For each blend picked on one half (deepest fall under 50% of the allowed drawdown), the rule's two lines were set from that half alone: full size while the room above the floor is at least twice the worst day at full size, one micro of each while it is at least twice the worst day at that size, stop below that. Every start day in the other half was then run both ways.</p>
<div class="wrap"><table class="scen"><tr><th>Check</th><th>Account</th><th>Tested</th><th>Held at one size</th><th>With the size rule</th><th>Stopped at the stop line</th></tr>{rule_rows}</table></div>
<h2>What this rests on</h2><ul>{''.join(f'<li>{n}</li>' for n in NOTES)}</ul>
</body></html>"""
open(sys.argv[1], "w", encoding="utf-8").write(page)
print("written", sys.argv[1])
