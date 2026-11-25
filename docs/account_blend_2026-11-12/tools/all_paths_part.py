"""Inside the desk: every filed strategy on the same last year of bars, each trade kept with the bars it was open
(epoch, high, low, close). Writes /tmp/all_paths.json. Nothing on the desk is changed."""
import json
import sys
from datetime import datetime, timezone

from futuresfund.account_mix import filed_rows, root_of, row_key
from futuresfund.backtrader_engine import _chart_of, script_as_run
from futuresfund.contracts import POINT_VALUE, TICK_SIZE
from futuresfund.learn import _with_contract_point
from futuresfund.library import _measured_script
from futuresfund.objective import ET
from futuresfund.pinets_engine import run_pinets
from futuresfund.research_bars import research_series
from futuresfund.strategy import pine_text

frames = {}
out = []
rows = filed_rows()
print(len(rows), "filed strategies", flush=True)
LO, HI, OUT = int(sys.argv[1]), int(sys.argv[2]), "/tmp/" + sys.argv[3]
for number, row in reversed([(i, r) for i, r in enumerate(rows, start=1) if LO <= i <= HI]):
    root, tf = root_of(row), str(row.get("timeframe") or "")
    name = f"{row.get('contract')} {tf} {str(row.get('title'))[:70]}"
    try:
        pine = _measured_script(row.get("source_sha")) or pine_text(str(row.get("file") or ""))
        if not pine:
            print(number, "NO SCRIPT", name, flush=True)
            continue
        if (root, tf) not in frames:
            chart = _chart_of(research_series(root, tf, until_hole=True))
            frames[(root, tf)] = chart.bars(chart.first(None))
        run = frames[(root, tf)]
        params = _with_contract_point(dict(row.get("params") or {}), root)
        trades = run_pinets(script_as_run(pine, params, root), run, tf, root)
        stamp = {datetime.fromtimestamp(b.epoch, timezone.utc).astimezone(ET).strftime("%Y-%m-%d %H:%M"): i for i, b in enumerate(run)}
        kept, missing = [], 0
        for t in trades:
            i, j = stamp.get(str(t.get("entry_time"))), stamp.get(str(t.get("exit_time")))
            if i is None or j is None:
                missing += 1
                continue
            kept.append({**{k: t.get(k) for k in ("side", "entry_time", "exit_time", "entry_price", "exit_price", "pnl", "size", "exit_signal", "adverse", "favorable")},
                         "bars": [[b.epoch, b.h, b.l, b.c] for b in run[i:j + 1]]})
        p = row.get("params") or {}
        out.append({"key": row_key(row), "id": row.get("id"), "title": row.get("title"), "contract": row.get("contract"), "root": root, "timeframe": tf,
                    "point": POINT_VALUE.get(root), "tick": TICK_SIZE.get(root), "stop": p.get("stop_dollars", row.get("stop_dollars")), "tp": p.get("tp_dollars"),
                    "contracts": p.get("trade_contracts", 1), "filed_profit": row.get("net_profit"), "filed_trades": row.get("trades"),
                    "file": row.get("file"), "source_sha": row.get("source_sha"), "params": p,
                    "from": datetime.fromtimestamp(run[0].epoch, timezone.utc).astimezone(ET).strftime("%Y-%m-%d %H:%M"),
                    "through": datetime.fromtimestamp(run[-1].epoch, timezone.utc).astimezone(ET).strftime("%Y-%m-%d %H:%M"),
                    "profit": round(sum(float(t["pnl"]) for t in trades), 2), "count": len(trades), "unmatched": missing, "trades": kept})
        print(number, name, "|", len(trades), "trades", out[-1]["profit"], "filed", row.get("net_profit"), "unmatched", missing, flush=True)
    except Exception as error:
        print(number, "ERROR", name, str(error)[:300], flush=True)
    json.dump(out, open(OUT, "w"))
print("done", len(out))
