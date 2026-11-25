# One blend for both accounts (2026-11-12)

The owner asked for a combination of strategies that passes the 100k evaluation (+$6,000 before falling
$3,500 below the highest point), keeps the 50k account ($2,000 under the highest point, the floor stops
rising at $52,600), makes money over the year and rarely breaches.

`account_blend_plan.html` is the full report. `three_scripts_backtest.html` is the earlier test of the
three scripts the owner planned to start (one full-size contract each), which breached both accounts
in the first week.

## The plan

Signals from the full-size 15-minute chart, orders on the micro contract.

| Strategy | Chart | Orders on | 100k evaluation | 50k |
|---|---|---|---|---|
| Smart Trail + POC Delta Combined | ES 15m | MES | 2 | 1 |
| EMA VWMA Cross | GC 15m | MGC | 2 | 1 |
| Smart Trail + POC Delta Combined | YM 15m | MYM | 2 | 1 |
| BOS 17k Redesign 1 (owner's script, Point Value 20) | NQ 15m | MNQ | 3 | 1 |

The scripts with their tested settings are in `exportedScripts/2026-11-12 account blend/`.

Size rule, checked at the start of each session day against the room above the account's floor:

- 100k evaluation: full size at $1,750 or more, one micro of each from $800 to $1,750, stop under $800.
- 50k: one micro of each at $500 or more, stop under $500. After the floor locks at $52,600:
  2 / 2 / 2 / 3 once the account is $4,000 above it, 3 / 3 / 3 / 4 at $6,000.

## How it was measured

Every filed strategy was rerun on the same last year of desk bars with each trade's bars kept
(`tools/all_paths_part.py`, run inside the desk). `tools/blend.py` puts strategies on one 15-minute
clock as micro contracts ($1.00 a side) and applies the account rules the strict way: the floor follows
the highest point including open profit, and every open trade counts at its worst price.

- `search.py`, `select_plans.py`, `widepass.py`: every blend of up to four strategies (one per market)
  at several sizes. For the evaluation the plan is the one with the best chance to pass with half the
  backtest's profit among those that breach in at most 2% of reshuffled years. The 50k uses the same
  four at one micro each, which breached in none of those years.
- `hindsight.py`: blends picked on one half of the year, measured on the other half.
- `hindsight_rule.py`: the size rule set on one half, run on every start day of the other half.
- `risk.py`: reshuffled years (blocks of 20 session days) and the size ladder.
- `run_final.py`, `build_report2.py`: the plan's numbers and the report.

To run it again: produce `merged_paths.json` from the desk (`merge.py` joins the worker files), put any
extra scripts in `owner_runs.json` in the same format (or `[]`), then run `hindsight.py 1.0`,
`widepass.py`, `run_final.py`, `hindsight_rule.py` and `build_report2.py <out.html>` from one folder.
In Git Bash pass the output name to `all_paths_part.py` without a leading `/tmp/`; the script adds it.
