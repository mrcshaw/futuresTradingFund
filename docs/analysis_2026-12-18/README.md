# Combined NQ day + evening script: analysis tooling (2026-12-18)

- `harness.py` — runs the combined script on the desk's own engine over the last 365 days of NQ 5-minute bars with any input changed (`--set name=value`), and reports all / first half / second half (split 2026-06-18), by kind, drawdown episodes (`dips`), trade diffs (`compare`), per-day P&L (`days`) and per-day market features (`features`). It expects the bar file `data/nq5_filled.json` next to it (written by `futuresfund.research_bars.research_series("NQ", "5m")` after the Databento fill) and the desk's `.venv-speech` Python.
- `build_combined.py` — builds `strategy_picks/NQ/Broad market NQ Open + Evening Pull 2 to 1 + Rides Combined 5m.pine` from the two owner scripts with asserted edits (evening identifiers prefixed `ev_`, the ride options, the chosen defaults, the results header).
- `lens_findings_and_checks.json` — the seven research lenses' findings and the adversarial checker's verdicts (about 160 backtests in all).

## The five-year test (2026-12-18)

- `fiveyear.py` — runs one script over the whole Databento download (2021-10-04 to 2026-12-18, 369,395 NQ 5-minute bars) and reports the whole span, each calendar year, the deepest drawdown episodes, and what `objective.acceptance_misses` says about each year with the live book's boxes. It reads `data/nq5_5y.json`, exported with `research_bars.full_series("NQ", "5m")` — the uncut read; `research_series` is quarantined to the last 365 days.
- `compare3.py` — the three scripts side by side over the five years, by calendar year, and on the desk's own research window.
- `build_final_combined.py` — builds `strategy_picks/NQ/Final NQ Open + Evening Pull 2 to 1 + Rides Combined 5m.pine` from the Final + Trend Ride and the evening 2-to-1 + ride, with asserted edits.

Result: over five years the Broad market pairing made +$157,220 with a $35,522 drawdown, the Final + evening pairing
+$140,161 with $39,618, and the Final + Trend Ride alone +$80,311 with $42,214. All three earned only in 2025 and
2026; each sat in a drawdown that opened in October 2021 and was not recovered until 2025.
