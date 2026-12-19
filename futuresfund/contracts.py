"""Futures roots. The desks analyze the Yahoo continuous contract. CrossTrade gets the instrument name from the alert."""

from __future__ import annotations

import re

# Longer roots first so MES matches before ES, and MNQ before NQ.
ROOTS = (
    "MNQ", "MES", "MYM", "M2K", "MCL", "MGC", "MBT", "SIL", "MHG",
    "NQ", "ES", "YM", "RTY", "CL", "NG", "QG", "QO", "GC", "SI", "HG",
    "LE", "GF", "PA", "PL",
    "ZB", "ZN", "ZF", "ZC", "ZS", "ZW",
    "6E", "6J", "6B", "6A", "6C",
    "BTC", "ETH",
)

# Shares and ETFs the desk stores (owner, 2026-12-18: QQQ and TQQQ, one folder an instrument). A share is not a
# contract: a point is a dollar, so there is no multiplier, and the position is a number of shares.
STOCKS = ("QQQ", "TQQQ")

# What a share costs to trade (owner, 2026-12-19: "add the stock costs"). Before this the desk had no tick size
# and no fee for a share, so it charged a futures tick, a quarter a side, where the real spread is a cent: 25
# times too much on a 600 dollar share. Three parts:
#   the spread     one tick, a cent, charged as slippage the same way the futures scripts charge it. US equities
#                  priced at a dollar or more quote in cents under Reg NMS rule 612. The half-penny amendment is
#                  not in force: the SEC moved its compliance date to the first business day of November 2027.
#   the broker     dollars a share a side. Nothing at a retail broker on QQQ and TQQQ, so this is zero.
#   the regulator  the SEC's Section 31 fee, a rate on the dollars sold, charged on the sell leg only: $20.60 a
#                  million dollars from 4 April 2026 (it was $27.80, then nil from 14 May 2025). A strategy
#                  charges a commission on both legs, so the desk charges half the rate on each and a round trip
#                  pays it once. FINRA's Trading Activity Fee, $0.000195 a share sold, is a thirtieth of that on
#                  a 600 dollar share; add it to SHARE_FEE if a cheaper share is ever traded.
SHARE_FEE = 0.0
SEC_FEE_PER_MILLION = 20.60
SHARE_FEE_PERCENT = round(SEC_FEE_PER_MILLION / 1_000_000 / 2 * 100, 6)

# Minimum price increment. One tick of slippage on ES is 0.25 points, which is $12.50.
TICK_SIZE = {
    "ES": 0.25, "MES": 0.25, "NQ": 0.25, "MNQ": 0.25, "YM": 1, "MYM": 1,
    "RTY": 0.1, "M2K": 0.1, "CL": 0.01, "MCL": 0.01, "GC": 0.1, "MGC": 0.1, "QO": 0.25,
    "SI": 0.005, "SIL": 0.005, "NG": 0.001, "MBT": 5, "BTC": 5,
    # Live cattle and feeder cattle (owner, 2026-11-30): 0.025 cents a pound, $10 on LE (40,000 lb) and
    # $12.50 on GF (50,000 lb). Neither has a micro.
    "LE": 0.025, "GF": 0.025,
    # Copper, palladium and platinum (owner, 2026-12-02): HG 0.0005 ($12.50 on 25,000 lb), MHG a tenth of HG,
    # PA 0.50 ($50 on 100 oz), PL 0.10 ($5 on 50 oz).
    "HG": 0.0005, "MHG": 0.0005, "PA": 0.5, "PL": 0.1,
    # A share quotes in cents (owner, 2026-12-19), so one tick of slippage is a cent.
    "QQQ": 0.01, "TQQQ": 0.01,
}

# Dollar value of one point, for the book display only.
POINT_VALUE = {
    "ES": 50, "MES": 5, "NQ": 20, "MNQ": 2, "YM": 5, "MYM": 0.5,
    "RTY": 50, "M2K": 5, "CL": 1000, "MCL": 10, "NG": 10000, "QG": 2500,
    "GC": 100, "MGC": 10, "QO": 50, "SI": 5000, "SIL": 1000, "HG": 25000, "MHG": 2500, "PA": 100, "PL": 50,
    "LE": 400, "GF": 500,
    "ZB": 1000, "ZN": 1000, "ZF": 1000,
    "ZC": 50, "ZS": 50, "ZW": 50,
    "6E": 125000, "6J": 12500000, "6B": 62500, "6A": 100000, "6C": 100000,
    "BTC": 5, "MBT": 0.1, "ETH": 50,
    # A share has no multiplier: a dollar of price is a dollar, and the position is a share count.
    "QQQ": 1, "TQQQ": 1,
}

# Markets that trade one day session instead of CME Globex hours: (open, close) in New York minutes of the day,
# Monday to Friday. Live and feeder cattle trade 8:30 to 13:05 Chicago, 9:30 to 14:05 New York (owner, 2026-11-30).
DAY_SESSION = {
    "LE": (9 * 60 + 30, 14 * 60 + 5), "GF": (9 * 60 + 30, 14 * 60 + 5),
    # The regular session for a US share is 9:30 to 16:00 New York. What trades before and after it is thin and
    # the desk does not trade it, so a share's bars are built from the open the way the cattle bars are.
    "QQQ": (9 * 60 + 30, 16 * 60), "TQQQ": (9 * 60 + 30, 16 * 60),
}

_SAFE_INSTRUMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .!/_\-]{0,40}$")


def product_root(name: str) -> str:
    """The root this desk stores. Gold is GC. GOLD is not a root."""
    text = (name or "").upper().strip()
    if text in {"GOLD", "XAU", "XAUUSD"}:
        return "GC"
    return text


def is_stock(name: str) -> bool:
    """Is this a share or ETF the desk stores, rather than a futures contract?"""
    return product_root(name) in STOCKS


def root_of(instrument: str) -> str:
    text = (instrument or "").upper().strip()
    if ":" in text:
        text = text.split(":")[-1]
    text = text.replace("=F", "").replace("1!", "").strip()
    token = product_root(text.split()[0] if text else "")
    # A share is its own root and matches whole: QQQ is not a futures root and does not start with one.
    if token in STOCKS:
        return token
    for root in ROOTS:
        if token.startswith(root):
            return root
    raise ValueError(f"{instrument!r} is not a futures root this desk knows.")


def yahoo_symbol(instrument: str) -> str:
    return f"{root_of(instrument)}=F"


def tick_size(instrument: str) -> float:
    root = root_of(instrument)
    try:
        return TICK_SIZE[root]
    except KeyError as exc:
        raise ValueError(f"{root} has no tick size on this desk.") from exc


def check_instrument(instrument: str) -> str:
    cleaned = " ".join((instrument or "").strip().split())
    if not _SAFE_INSTRUMENT.fullmatch(cleaned):
        raise ValueError("Instrument contains characters CrossTrade would misread.")
    root_of(cleaned)
    return cleaned


def crosstrade_name(instrument: str) -> str:
    """A continuous name when the caller typed only the root."""
    cleaned = check_instrument(instrument)
    if cleaned.upper() in ROOTS:
        return f"{cleaned.upper()}1!"
    return cleaned
