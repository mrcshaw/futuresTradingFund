"""The desk side switch: one input that sets which side a script trades (owner, 2026-11-28).

The owner asked for scripts split into longs-only and shorts-only copies for the weekly and the trend blends,
the trend blends trading with the trend by default, and "a mechanism within the scripts to switch from longs
only to shorts only with an indication added to the script to show the change".

The switch is a block of inputs written right after the strategy() declaration, and a guard on every
strategy.entry. Its Trade side input has four choices:
- Both sides: the script trades exactly as written.
- Longs only / Shorts only: an entry the other way never opens a trade. It only closes an open trade on the other
  side, the way TradingView's strategy.risk.allow_entry_in does (the trend blends' one-side copies until now).
- With the trend: longs while the trend chart reads up, shorts while it reads down, both while it ranges. The
  trend is read the way the desk reads it (futuresfund/trend.py): the same indicator, length and timeframe, from
  closed trend bars only, turning only once a new reading holds for the set number of closed bars in a row.

The chart shows the change: a "Shorts only" or "Longs only" label on the bar where the side changes, a box in the
bottom-right corner with the side in use and the trend reading, and, when asked, the chart shaded by side.

The script's entries, exits and values are otherwise as written: with Both sides set, every trade is the same.
"""

from __future__ import annotations

import re

from futuresfund.entry_filters import _call_end, _entry_parts

MARK = "// ===== DESK SIDE SWITCH"
END_MARK = "// ===== END DESK SIDE SWITCH ====="
GROUP = "Desk side switch"
SIDE_INPUT = "desk_side"
LONG_OK = "desk_long_ok"
SHORT_OK = "desk_short_ok"

# side key -> the Trade side choice in the script
SIDES = {"both": "Both sides", "long": "Longs only", "short": "Shorts only", "trend": "With the trend"}
WORDS = {"both": "both sides", "long": "longs only", "short": "shorts only", "trend": "with the trend"}
# the desk's trend indicators (trend.INDICATORS) -> the Trend indicator choice in the script
INDICATORS = {"ema_slope": "EMA slope", "ema_cross": "EMA cross", "adx": "ADX / DMI", "supertrend": "Supertrend",
              "regression": "Regression slope"}
# the desk's trend timeframes -> TradingView's
TIMEFRAMES = {"1h": "60", "4h": "240", "1D": "D"}
DEFAULT_TREND = {"indicator": "adx", "timeframe": "4h", "length": 14, "hold": 3}

_ENTRY = re.compile(r"^([ \t]*)strategy\.entry[ \t]*\(")
_ANY_ENTRY = re.compile(r"\bstrategy\.entry[ \t]*\(")
_DECLARATION = re.compile(r"(?m)^[ \t]*strategy[ \t]*\(")
_SIDE_LINE = re.compile(rf'(?m)^({SIDE_INPUT}[ \t]*=[ \t]*input\.string\([ \t]*)"([^"]*)"')
_TREND_LINES = {
    "timeframe": re.compile(r'(?m)^(desk_trend_tf[ \t]*=[ \t]*input\.timeframe\([ \t]*)"([^"]*)"'),
    "indicator": re.compile(r'(?m)^(desk_trend_ind[ \t]*=[ \t]*input\.string\([ \t]*)"([^"]*)"'),
    "length": re.compile(r"(?m)^(desk_trend_len[ \t]*=[ \t]*input\.int\([ \t]*)(\d+)"),
    "hold": re.compile(r"(?m)^(desk_trend_hold[ \t]*=[ \t]*input\.int\([ \t]*)(\d+)"),
}


# Research's own values for the side (owner, 2026-11-28: "it should be decided by the researchers based on the results
# of the backtesting"). A run's settings carrying PARAM get the switch set to that side wherever the script is built
# (strategy._apply_inputs): research runs, the proving copies, the library's Copy and the blends. TREND_PARAM keeps the
# trend setting a With the trend run was measured on, so the filed script reads the same trend later.
PARAM = "desk_trade_side"
TREND_PARAM = "desk_trade_trend"
PARAM_SIDES = ("long", "short", "trend")


class SwitchError(ValueError):
    """The script cannot take the switch: an entry the guard cannot reach would still trade both sides."""


def trend_text(setting: dict | None) -> str:
    """A trend setting as one value: "adx/4h/14/3"."""
    found = trend_setting(setting or {})
    return f"{found['indicator']}/{found['timeframe']}/{found['length']}/{found['hold']}"


def parse_trend(text) -> dict | None:
    parts = str(text or "").split("/")
    if len(parts) != 4:
        return None
    try:
        return trend_setting({"indicator": parts[0], "timeframe": parts[1], "length": int(parts[2]), "hold": int(parts[3])})
    except (TypeError, ValueError):
        return None


def allow_rule(pine: str, side: str) -> str:
    """TradingView's own one-side rule at the end, for a script the switch cannot take (weekly_blend.on_side)."""
    direction = {"long": "strategy.direction.long", "short": "strategy.direction.short"}[side]
    return (pine.rstrip("\n") + "\n"
            f"// ===== DESK TREND SIDE: {side}s only =====\n"
            f"strategy.risk.allow_entry_in({direction})\n")


def side_params(params: dict | None) -> dict:
    """The side values in a run's settings, when it has them."""
    params = params or {}
    if params.get(PARAM) not in PARAM_SIDES:
        return {}
    out = {PARAM: params[PARAM]}
    if params.get(TREND_PARAM):
        out[TREND_PARAM] = params[TREND_PARAM]
    return out


def apply_param(text: str, params: dict | None) -> str:
    """The script with the switch set to the side its settings carry; without that value, the script as it is.

    A fixed side the switch cannot take uses TradingView's own rule instead. With the trend that it cannot take is left
    as it is: research only proposes it when the switch takes the script (can_switch)."""
    side = (params or {}).get(PARAM)
    if side not in PARAM_SIDES or not text:
        return text
    trend = parse_trend((params or {}).get(TREND_PARAM)) if side == "trend" else None
    try:
        return add(text, side, trend)
    except SwitchError:
        if side == "trend" or "allow_entry_in" in text:
            return text
        return allow_rule(text, side)


def can_switch(pine: str, side: str = "trend") -> bool:
    return try_add(pine or "", side)[1] is None


def side_split(trades: list[dict]) -> dict:
    """{"long": [profit, trades, won], "short": [...]} from a backtest's closed trades."""
    out = {"long": [0.0, 0, 0], "short": [0.0, 0, 0]}
    for trade in trades or ():
        side = trade.get("side")
        if side not in out or trade.get("pnl") is None or not trade.get("exit_time", True):
            continue
        pnl = float(trade["pnl"])
        out[side][0] += pnl
        out[side][1] += 1
        out[side][2] += 1 if pnl > 0 else 0
    return {side: [round(values[0], 2), values[1], values[2]] for side, values in out.items()}


def trend_setting(trend: dict | None = None) -> dict:
    """The trend the With the trend choice reads: the one given, else the desk's own (the Trend blends page)."""
    found = dict(DEFAULT_TREND)
    if trend is None:
        trend = desk_trend()
    for key in ("indicator", "timeframe", "length", "hold"):
        if (trend or {}).get(key) not in (None, "", "best"):
            found[key] = trend[key]
    if found["indicator"] not in INDICATORS:
        found["indicator"] = DEFAULT_TREND["indicator"]
    if found["timeframe"] not in TIMEFRAMES:
        found["timeframe"] = DEFAULT_TREND["timeframe"]
    found["length"] = max(2, int(found["length"] or 2))
    found["hold"] = max(1, int(found["hold"] or 1))
    return found


def desk_trend() -> dict:
    """The trend setting the Trend blends use now: the owner's pick or the one that scored best."""
    from futuresfund import trend as trend_mod

    out = {"hold": trend_mod.CONFIRM_BARS}
    try:
        from futuresfund import trend_blend
        from futuresfund import weekly_blend as wb

        used = (wb._read(trend_blend.result_path(), {}) or {}).get("used") or {}
        for key in ("indicator", "timeframe", "length"):
            if used.get(key):
                out[key] = used[key]
    except Exception:
        pass
    return out


def has(pine: str) -> bool:
    return MARK in (pine or "")


def side_in(pine: str) -> str | None:
    """The side the script's switch is set to, or None when it has no switch."""
    found = _SIDE_LINE.search(pine or "")
    if found is None:
        return None
    return next((key for key, label in SIDES.items() if label == found.group(2)), None)


def describe(side: str, trend: dict | None = None) -> str:
    """A few words on a side: "shorts only", or "with the trend (ADX / DMI 14 on the 4-hour chart)"."""
    if side != "trend":
        return WORDS.get(side, "both sides")
    setting = trend_setting(trend)
    chart = {"1h": "1-hour", "4h": "4-hour", "1D": "daily"}[setting["timeframe"]]
    return f"with the trend ({INDICATORS[setting['indicator']]} {setting['length']} on the {chart} chart)"


def _block(side: str, trend: dict, newline: str) -> str:
    tf = TIMEFRAMES[trend["timeframe"]]
    indicator = INDICATORS[trend["indicator"]]
    options = ", ".join(f'"{label}"' for label in SIDES.values())
    indicators = ", ".join(f'"{label}"' for label in INDICATORS.values())
    group = f'group="{GROUP}"'
    lines = [
        f"{MARK}: which side this script trades (owner, 2026-11-28) =====",
        "// Both sides trades as written. Longs only or Shorts only takes one side: a signal the other way only closes",
        "// the open trade on that side, as TradingView's strategy.risk.allow_entry_in does. With the trend takes longs",
        "// while the trend chart reads up, shorts while it reads down and both while it ranges. The trend is read from",
        "// closed trend bars only and turns once a new reading holds for the set number of closed bars in a row.",
        "// A label marks each bar where the side changes; the box in the bottom-right corner shows the side in use.",
        f'{SIDE_INPUT} = input.string("{SIDES[side]}", "Trade side", options=[{options}], {group})',
        f'desk_trend_tf = input.timeframe("{tf}", "Trend chart", {group})',
        f'desk_trend_ind = input.string("{indicator}", "Trend indicator", options=[{indicators}], {group})',
        f'desk_trend_len = input.int({trend["length"]}, "Trend length", minval=2, {group})',
        f'desk_trend_hold = input.int({trend["hold"]}, "Closed trend bars before the trend turns", minval=1, {group})',
        f'desk_side_shade = input.bool(false, "Shade the chart by side", {group})',
        "",
        "// The trend as the desk reads it (futuresfund/trend.py): 1 up, -1 down, 0 ranging, na while warming up.",
        "// EMAs start at the first close; the ATR and the ADX lines are Wilder averages that start at their first value.",
        "desk_trend_read(string ind, int len, int hold) =>",
        "    float desk_tr = na(close[1]) ? high - low : math.max(high - low, math.abs(high - close[1]), math.abs(low - close[1]))",
        "    // No var inside the function: each running value starts from its own last bar (x[1]), which every engine runs.",
        "    float desk_atr14 = na",
        "    desk_atr14 := na(desk_atr14[1]) ? desk_tr : desk_atr14[1] + (desk_tr - desk_atr14[1]) / 14.0",
        "    float desk_atrn = na",
        "    desk_atrn := na(desk_atrn[1]) ? desk_tr : desk_atrn[1] + (desk_tr - desk_atrn[1]) / len",
        "    float desk_slow = na",
        "    desk_slow := na(desk_slow[1]) ? close : desk_slow[1] + 2.0 / (len + 1.0) * (close - desk_slow[1])",
        "    int desk_fast_len = math.max(2, math.round(len * 0.4))",
        "    float desk_fast = na",
        "    desk_fast := na(desk_fast[1]) ? close : desk_fast[1] + 2.0 / (desk_fast_len + 1.0) * (close - desk_fast[1])",
        "    // EMA slope: close above a rising EMA is up, below a falling EMA is down.",
        "    int desk_step = math.max(1, int(math.floor(len / 10)))",
        "    float desk_es = bar_index < math.max(len, desk_step) ? na : close > desk_slow and desk_slow > desk_slow[desk_step] ? 1.0 : close < desk_slow and desk_slow < desk_slow[desk_step] ? -1.0 : 0.0",
        "    // EMA cross: the fast EMA against the slow one; within a quarter of an ATR is ranging.",
        "    float desk_gap = desk_fast - desk_slow",
        "    float desk_ec = bar_index < len ? na : desk_gap > 0.25 * desk_atr14 ? 1.0 : desk_gap < -0.25 * desk_atr14 ? -1.0 : 0.0",
        "    // ADX / DMI: ADX at 20 or more is a trend, its direction from +DI against -DI.",
        "    float desk_up = high - high[1]",
        "    float desk_dn = low[1] - low",
        "    float desk_pdm = na(high[1]) ? 0.0 : desk_up > desk_dn and desk_up > 0 ? desk_up : 0.0",
        "    float desk_mdm = na(high[1]) ? 0.0 : desk_dn > desk_up and desk_dn > 0 ? desk_dn : 0.0",
        "    float desk_p = na",
        "    desk_p := na(desk_p[1]) ? desk_pdm : desk_p[1] + (desk_pdm - desk_p[1]) / len",
        "    float desk_m = na",
        "    desk_m := na(desk_m[1]) ? desk_mdm : desk_m[1] + (desk_mdm - desk_m[1]) / len",
        "    float desk_pdi = desk_atrn != 0 ? 100.0 * desk_p / desk_atrn : 0.0",
        "    float desk_mdi = desk_atrn != 0 ? 100.0 * desk_m / desk_atrn : 0.0",
        "    float desk_dx = desk_pdi + desk_mdi != 0 ? 100.0 * math.abs(desk_pdi - desk_mdi) / (desk_pdi + desk_mdi) : 0.0",
        "    float desk_adx = na",
        "    desk_adx := na(desk_adx[1]) ? desk_dx : desk_adx[1] + (desk_dx - desk_adx[1]) / len",
        "    float desk_ad = bar_index < 2 * len ? na : desk_adx >= 20 ? (desk_pdi > desk_mdi ? 1.0 : -1.0) : 0.0",
        "    // Supertrend: ATR times 3 around the bar's middle; it always picks a side.",
        "    float desk_mid = (high + low) / 2.0",
        "    float desk_band_up = desk_mid + 3.0 * desk_atrn",
        "    float desk_band_lo = desk_mid - 3.0 * desk_atrn",
        "    float desk_upper = desk_band_up",
        "    float desk_lower = desk_band_lo",
        "    float desk_dir_st = 1.0",
        "    if not na(desk_upper[1])",
        "        desk_upper := desk_band_up < desk_upper[1] or close[1] > desk_upper[1] ? desk_band_up : desk_upper[1]",
        "        desk_lower := desk_band_lo > desk_lower[1] or close[1] < desk_lower[1] ? desk_band_lo : desk_lower[1]",
        "        desk_dir_st := desk_dir_st[1]",
        "        if desk_dir_st == 1.0 and close < desk_lower",
        "            desk_dir_st := -1.0",
        "        else if desk_dir_st == -1.0 and close > desk_upper",
        "            desk_dir_st := 1.0",
        "    float desk_su = bar_index < 2 * len ? na : desk_dir_st",
        "    // Regression slope: the least-squares slope over the length, as a move in ATRs; within one ATR is ranging.",
        "    float desk_rg = na",
        "    if bar_index >= len",
        "        float desk_sum = 0.0",
        "        for desk_j = 0 to len - 1",
        "            desk_sum := desk_sum + (desk_j - (len - 1) / 2.0) * close[len - 1 - desk_j]",
        "        float desk_move = desk_atr14 != 0 ? desk_sum / (len * (len * len - 1) / 12.0) * len / desk_atr14 : 0.0",
        "        desk_rg := desk_move > 1.0 ? 1.0 : desk_move < -1.0 ? -1.0 : 0.0",
        '    float desk_raw = ind == "EMA slope" ? desk_es : ind == "EMA cross" ? desk_ec : ind == "ADX / DMI" ? desk_ad : ind == "Supertrend" ? desk_su : desk_rg',
        "    // The trend turns only once the new reading has held for hold closed bars in a row.",
        "    float desk_kept = na",
        "    desk_kept := desk_kept[1]",
        "    float desk_run_side = na",
        "    desk_run_side := desk_run_side[1]",
        "    int desk_run = 0",
        "    desk_run := nz(desk_run[1])",
        "    if not na(desk_raw)",
        "        if na(desk_kept)",
        "            desk_kept := desk_raw",
        "        if desk_raw == desk_kept",
        "            desk_run_side := na",
        "            desk_run := 0",
        "        else",
        "            desk_run := not na(desk_run_side) and desk_raw == desk_run_side ? desk_run + 1 : 1",
        "            desk_run_side := desk_raw",
        "            if desk_run >= hold",
        "                desk_kept := desk_raw",
        "                desk_run_side := na",
        "                desk_run := 0",
        "    desk_kept[1]",
        "",
        "// The last trend bar that had closed when this bar opened, so a backtest never sees the future and a live chart never repaints.",
        "desk_trend = request.security(syminfo.tickerid, desk_trend_tf, desk_trend_read(desk_trend_ind, desk_trend_len, desk_trend_hold), lookahead=barmerge.lookahead_on)",
        f'desk_dir = {SIDE_INPUT} == "Longs only" ? 1.0 : {SIDE_INPUT} == "Shorts only" ? -1.0 : {SIDE_INPUT} == "With the trend" and not na(desk_trend) ? desk_trend : 0.0',
        f"{LONG_OK} = desk_dir >= 0",
        f"{SHORT_OK} = desk_dir <= 0",
        "",
        "// The change on the chart: a label where the side changes, the box with the side in use, and the shade when asked.",
        "desk_side_changed = bar_index > 0 and desk_dir != desk_dir[1]",
        'plotshape(desk_side_changed and desk_dir < 0, "Desk side: shorts only from here", shape.labeldown, location.abovebar, color.new(color.red, 0), text="Shorts only", textcolor=color.white, size=size.small)',
        'plotshape(desk_side_changed and desk_dir > 0, "Desk side: longs only from here", shape.labelup, location.belowbar, color.new(color.green, 0), text="Longs only", textcolor=color.white, size=size.small)',
        'plotshape(desk_side_changed and desk_dir == 0, "Desk side: both sides from here", shape.diamond, location.top, color.new(color.gray, 0), text="Both sides", textcolor=color.gray, size=size.tiny)',
        'bgcolor(desk_side_shade and desk_dir < 0 ? color.new(color.red, 90) : desk_side_shade and desk_dir > 0 ? color.new(color.green, 90) : na, title="Desk side shade")',
        "var table desk_side_box = table.new(position.bottom_right, 1, 2, border_width=1)",
        "if barstate.islast",
        '    desk_now = desk_dir < 0 ? "Shorts only" : desk_dir > 0 ? "Longs only" : "Both sides"',
        '    desk_read = na(desk_trend) ? "warming up" : desk_trend > 0 ? "up" : desk_trend < 0 ? "down" : "ranging"',
        f'    table.cell(desk_side_box, 0, 0, "Trade side: " + {SIDE_INPUT} + (desk_side == "With the trend" ? " - now " + desk_now : ""), text_color=color.white, bgcolor=desk_dir < 0 ? color.new(color.red, 20) : desk_dir > 0 ? color.new(color.green, 20) : color.new(color.gray, 20), text_size=size.small)',
        '    table.cell(desk_side_box, 0, 1, "Trend " + desk_trend_ind + " " + str.tostring(desk_trend_len) + " on " + desk_trend_tf + ": " + desk_read, text_color=color.white, bgcolor=color.new(color.gray, 30), text_size=size.small)',
        END_MARK,
    ]
    return newline.join(lines) + newline


def _guard_entries(text: str, newline: str) -> tuple[str, int, int]:
    """Each strategy.entry statement under the side guard. Returns the text, how many were guarded and how many
    strategy.entry calls there are in all."""
    out: list[str] = []
    guarded = 0
    index = 0
    while index < len(text):
        line_end = text.find("\n", index)
        line_end = len(text) if line_end < 0 else line_end + 1
        line = text[index:line_end]
        found = _ENTRY.match(line)
        if found is None:
            out.append(line)
            index = line_end
            continue
        start = index + found.end() - 1
        end = _call_end(text, start)
        call = text[start - len("strategy.entry"):end] if end is not None else ""
        parts = _entry_parts(call) if call else None
        if parts is None:
            out.append(line)
            index = line_end
            continue
        entry_id, direction = parts
        statement_end = text.find("\n", end)
        statement_end = len(text) if statement_end < 0 else statement_end + 1
        statement = text[index:statement_end]
        if text[end:statement_end].strip():
            # Something else on the same line after the call: leave it, and the count below refuses the script.
            out.append(line)
            index = line_end
            continue
        indent = found.group(1)
        step = "\t" if "\t" in indent else "    "
        if direction == "strategy.long":
            allowed, other = LONG_OK, "strategy.position_size < 0"
        elif direction == "strategy.short":
            allowed, other = SHORT_OK, "strategy.position_size > 0"
        else:
            allowed = f"(({direction}) == strategy.long ? {LONG_OK} : {SHORT_OK})"
            other = f"strategy.position_size * (({direction}) == strategy.long ? 1 : -1) < 0"
        when = re.search(r"\bwhen[ \t]*=(?!=)[ \t]*([^,]+?)[ \t]*(?:,|\)$)", " ".join(call.split()))
        if when:
            other = f"({when.group(1)}) and {other}"
        body = "".join((step + piece if piece.strip() else piece) for piece in statement.splitlines(keepends=True))
        if not body.endswith("\n"):
            body += newline
        word = "longs" if direction == "strategy.short" else "shorts" if direction == "strategy.long" else "one side"
        # A signal the side does not take only closes the open trade the other way (TradingView's allow_entry_in).
        out.append(
            f"{indent}if {allowed}{newline}{body}"
            f"{indent}else if {other}{newline}"
            f'{indent}{step}strategy.close_all(comment={entry_id} + " ({word} only)"){newline}'
        )
        guarded += 1
        index = statement_end
    joined = "".join(out)
    return joined, guarded, len(_ANY_ENTRY.findall(_code_only(text)))


def _code_only(text: str) -> str:
    """The text without // comments, so a commented-out entry is not counted."""
    return "\n".join(line.split("//", 1)[0] for line in (text or "").splitlines())


def _declaration_end(text: str) -> int | None:
    found = _DECLARATION.search(text)
    if found is None:
        return None
    end = _call_end(text, text.index("(", found.start()))
    if end is None:
        return None
    anchor = text.find("\n", end)
    return len(text) if anchor < 0 else anchor + 1


def set_side(pine: str, side: str, trend: dict | None = None) -> str:
    """A script that has the switch, set to this side (and, with a trend given, that trend)."""
    if side not in SIDES:
        raise ValueError(f"Unknown side {side!r}.")
    text = _SIDE_LINE.sub(lambda m: f'{m.group(1)}"{SIDES[side]}"', pine, count=1)
    if trend is not None:
        setting = trend_setting(trend)
        values = {"timeframe": f'"{TIMEFRAMES[setting["timeframe"]]}"', "indicator": f'"{INDICATORS[setting["indicator"]]}"',
                  "length": str(setting["length"]), "hold": str(setting["hold"])}
        for key, pattern in _TREND_LINES.items():
            text = pattern.sub(lambda m, v=values[key]: f"{m.group(1)}{v}", text, count=1)
    return text


def add(pine: str, side: str = "both", trend: dict | None = None) -> str:
    """The script with the side switch, set to this side. A script that already has it is only set.

    Raises SwitchError when a strategy.entry cannot be guarded (on one line with other code, inside a one-line
    function), so a copy that says "shorts only" never takes a long.
    """
    if side not in SIDES:
        raise ValueError(f"Unknown side {side!r}.")
    if not pine:
        raise SwitchError("No script.")
    if has(pine):
        return set_side(pine, side, trend if trend is not None else None)
    if re.search(r"(?m)^//@version=[1-4]\b", pine):
        raise SwitchError("The side switch needs Pine version 5 or 6.")
    newline = "\r\n" if "\r\n" in pine else "\n"
    anchor = _declaration_end(pine)
    if anchor is None:
        raise SwitchError("No strategy() declaration.")
    guarded_text, guarded, _after = _guard_entries(pine[anchor:], newline)
    total = len(_ANY_ENTRY.findall(_code_only(pine)))
    if not guarded or guarded != total:
        raise SwitchError(f"{total - guarded} of {total} strategy.entry calls cannot take the side guard.")
    head = pine[:anchor]
    if not head.endswith("\n"):
        head += newline
    return head + _block(side, trend_setting(trend), newline) + guarded_text


def try_add(pine: str, side: str = "both", trend: dict | None = None) -> tuple[str, str | None]:
    """add() that never raises: the script with the switch and None, or the script as it was and the reason."""
    try:
        return add(pine, side, trend), None
    except SwitchError as error:
        return pine, str(error)


def remove(pine: str) -> str:
    """The script without the switch: its block and the guards, each entry back as written."""
    if not has(pine):
        return pine
    newline = "\r\n" if "\r\n" in pine else "\n"
    lines = pine.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    index = 0
    guard = re.compile(rf"^([ \t]*)if (?:{LONG_OK}|{SHORT_OK}|\(\(.*\) == strategy\.long \? {LONG_OK} : {SHORT_OK}\))[ \t]*$")
    while index < len(lines):
        line = lines[index]
        if line.startswith(MARK):
            while index < len(lines) and lines[index].strip() != END_MARK:
                index += 1
            index += 1
            continue
        found = guard.match(line)
        if found:
            indent = found.group(1)
            cursor = index + 1
            deeper = None
            while cursor < len(lines) and lines[cursor].strip() and not lines[cursor].startswith(indent + "else if "):
                current = lines[cursor]
                if deeper is None:
                    deeper = current[: len(current) - len(current.lstrip(" \t"))]
                out.append(indent + current[len(deeper):])
                cursor += 1
            # the else-if and its close_all line
            if cursor < len(lines) and lines[cursor].startswith(indent + "else if "):
                cursor += 2
            index = cursor
            continue
        out.append(line)
        index += 1
    return newline.join(out)
