"""Market news, scored for impact on NQ, ES and GC, with what the market did after it (owner, 2026-12-10).

The owner, after the FOMC move of 2026-12-09: "i didnt see anything special from the application during the massive
unprecedented moves made today ... implement a better feature and alerting system to impactful news on the markets
like nasdaq, s and p and gold." Sources: FinancialJuice (squawk), Reuters, CNN and Yahoo Finance (through Google News,
since their own feeds are gone or blocked), the New York Times, CNBC, MarketWatch, ForexLive, the Federal Reserve, and
the ForexFactory calendar for scheduled events. None needs a key.

Every poll:
- Headlines are read from each feed on its own interval (FinancialJuice refuses requests that come too often), cleaned,
  and merged when several sources carry the same story.
- Each story gets an impact score from 0 to 10: its topics (the Fed, inflation, jobs, tariffs, war, gold, megacap tech),
  urgent words, a squawk source, and how many sources carry it; and the markets it moves.
- The desk's own 1-minute alert candles give the move in NQ, ES and GC 5, 15 and 30 minutes after each story, as points
  and as a multiple of a normal 15-minute move. A 5-minute move four times the normal size is a big move, with the
  stories from the 15 minutes before it.
- Only what really moved the market is posted to headquarters and emailed to the Market news addresses on the
  Notifications page (owner, 2026-12-18: "there are way too many ... only really large moves, not every move", and news
  "when the news affects the market in a large way, not every small news"): a move at least EMAIL_MOVE_SHARE of that
  market's normal day range and EMAIL_MOVE_X times a normal 5-minute move, moves in NQ, ES and gold within 15 minutes of
  each other as one email; and a story whose market moved at least EMAIL_NEWS_SHARE of a normal day range within 30
  minutes of it. At most EMAILS_A_DAY of each a day. The page still lists every story, move and calendar event, and the
  15 minutes before a high-impact US calendar event are posted to headquarters, not emailed. On 15 to 18 December 2026
  the old rule (every move four times the normal 5-minute size) sent 152 move emails; this one sends 6.
Nothing here places an order.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import statistics
import threading
import time
import traceback
import xml.etree.ElementTree as XML
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
ROOTS = ("NQ", "ES", "GC")
POLL_SECONDS = 60
KEEP_SECONDS = 3 * 86400
ALERT_SCORE = 8.0              # a story at or above this is posted and emailed (7 sent a dozen a Fed day)
FRESH_SECONDS = 20 * 60        # and only while it is news: published in the last 20 minutes
BIG_MOVE = 4.0                 # a 5-minute move this many times the normal size is a big move
CALENDAR_WARN_SECONDS = 15 * 60
EMAIL_MOVE_X = 8.0             # an emailed move is at least this many times a normal 5-minute move
EMAIL_MOVE_SHARE = 0.35        # and at least this share of the market's normal day-session range
EMAIL_NEWS_SCORE = 6.0         # a story worth watching for its reaction (the page still scores every story)
EMAIL_NEWS_SHARE = 0.25        # an emailed story moved its market at least this share of a normal day range in 30 minutes
EMAIL_NEWS_WAIT = 60 * 60      # a story is emailed only within this long of its first appearance
EMAILS_A_DAY = 2               # at most this many move emails and this many news emails a New York day
GROUP_SECONDS = 15 * 60        # moves in several markets this close together are one email
DAY_RANGE_SESSIONS = 20        # the normal day range is the median of this many day sessions
SAME_STORY = 0.5               # word overlap at which two headlines are one story
_GOOGLE = "https://news.google.com/rss/search?hl=en-US&gl=US&ceid=US:en&q="

FEEDS = (
    {"name": "FinancialJuice", "url": "https://www.financialjuice.com/feed.ashx?xy=rss", "every": 180, "squawk": True},
    {"name": "ForexLive", "url": "https://www.forexlive.com/feed/news", "every": 120, "squawk": True},
    {"name": "Reuters", "url": _GOOGLE + "site:reuters.com+(markets+OR+fed+OR+stocks+OR+gold+OR+economy)+when:1d", "every": 300},
    {"name": "CNN", "url": _GOOGLE + "site:cnn.com+(business+OR+markets+OR+economy+OR+fed)+when:1d", "every": 600},
    {"name": "Yahoo Finance", "url": "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%5EGSPC,%5EIXIC,GC%3DF&region=US&lang=en-US", "every": 300},
    {"name": "New York Times", "url": "https://rss.nytimes.com/services/xml/rss/nyt/Business.xml", "every": 600},
    {"name": "New York Times", "url": "https://rss.nytimes.com/services/xml/rss/nyt/Economy.xml", "every": 600},
    {"name": "CNBC", "url": "https://www.cnbc.com/id/100003114/device/rss/rss.html", "every": 300},
    {"name": "CNBC", "url": "https://www.cnbc.com/id/20910258/device/rss/rss.html", "every": 300},
    {"name": "MarketWatch", "url": "https://feeds.content.dowjones.io/public/rss/mw_topstories", "every": 300},
    {"name": "Federal Reserve", "url": "https://www.federalreserve.gov/feeds/press_all.xml", "every": 300},
)
CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.xml"
CALENDAR_EVERY = 3600

ALL = ("NQ", "ES", "GC")
# topic: (phrases, weight, markets). A phrase is matched on word edges.
TOPICS = {
    "Fed": (("fomc", "federal reserve", "fed", "powell", "warsh", "rate hike", "rate cut", "hikes rates", "cuts rates",
             "raises rates", "lowers rates", "rate decision", "dot plot", "basis points", "bps", "fed funds"), 4.0, ALL),
    "Inflation": (("cpi", "inflation", "ppi", "pce", "consumer prices"), 3.0, ALL),
    "Jobs": (("payrolls", "nonfarm", "non-farm", "jobless claims", "unemployment rate", "jobs report"), 3.0, ALL),
    "Tariffs": (("tariff", "tariffs", "trade war", "export ban", "export controls", "sanctions"), 3.0, ALL),
    "War": (("war", "missile", "missiles", "attack", "invasion", "airstrike", "military", "nuclear", "ceasefire"), 3.0, ALL),
    "Growth": (("gdp", "retail sales", "ism", "recession", "pmi"), 2.0, ALL),
    "Rates": (("treasury yields", "bond yields", "10-year", "yields", "debt ceiling", "shutdown", "default"), 2.0, ALL),
    "Gold": (("gold", "bullion", "precious metals", "safe haven", "safe-haven", "silver"), 2.5, ("GC",)),
    "Dollar": (("dollar", "dxy", "greenback"), 1.5, ("GC",)),
    "Tech": (("nvidia", "apple", "microsoft", "alphabet", "google", "amazon", "meta", "tesla", "broadcom", "semiconductor",
              "chipmaker", "chip stocks", "ai stocks"), 2.0, ("NQ",)),
    "Stocks": (("stocks", "s&p 500", "s&p", "nasdaq", "dow", "wall street", "stock futures", "equities"), 1.0, ("NQ", "ES")),
}
URGENT = ("breaking", "unexpected", "unexpectedly", "surprise", "surprises", "emergency", "unprecedented", "plunge",
          "plunges", "surge", "surges", "soar", "soars", "crash", "crashes", "tumble", "tumbles", "shock", "biggest",
          "record", "hike", "hikes", "spikes", "sinks", "slumps", "jumps")
_LOCK = threading.Lock()
_RUNNING = {"on": False}
_CANDLES: dict = {}


def state_path() -> Path:
    return Path.home() / ".futuresfund" / "news.json"


def _load() -> dict:
    try:
        data = json.loads(state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return data if isinstance(data, dict) else {}


def _save(state: dict) -> None:
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1, default=str), encoding="utf-8")
    tmp.replace(path)


def _http_get(url: str) -> str:
    import urllib.request

    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (futures desk news reader)"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.read().decode("utf-8", "replace")


# --------------------------------------------------------------------------- reading the feeds

def parse_feed(text: str, source: str) -> list[dict]:
    """The items of an RSS feed: title, link, published (epoch seconds) and source. A Google News title ends in
    " - Publisher", which is taken off; a story from another publisher keeps that publisher's name."""
    try:
        root = XML.fromstring(text)
    except XML.ParseError:
        return []
    out = []
    for item in root.iter("item"):
        title = html.unescape((item.findtext("title") or "").strip())
        if not title:
            continue
        published = None
        stamp = item.findtext("pubDate") or ""
        try:
            published = parsedate_to_datetime(stamp).timestamp() if stamp else None
        except (TypeError, ValueError):
            published = None
        name = source
        if "news.google.com" in (item.findtext("link") or "") or item.find("source") is not None:
            cut = title.rsplit(" - ", 1)
            if len(cut) == 2 and len(cut[1]) < 40:
                title = cut[0].strip()
                if source not in ("Reuters", "CNN", "Yahoo Finance"):
                    name = cut[1].strip()
        title = re.sub(r"^\s*(FinancialJuice|FJ)\s*:\s*", "", title)
        out.append({"title": title, "link": (item.findtext("link") or "").strip(), "published": published, "source": name})
    return out


def parse_calendar(text: str) -> list[dict]:
    """US high- and medium-impact events of the week, with the time in epoch seconds (the feed's times are GMT)."""
    out = []
    for block in re.findall(r"<event>(.*?)</event>", text or "", re.S):
        fields = dict(re.findall(r"<(\w+)>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</\1>", block, re.S))
        if fields.get("country") != "USD" or fields.get("impact") not in ("High", "Medium"):
            continue
        when = None
        try:
            day = datetime.strptime(fields.get("date", ""), "%m-%d-%Y")
            clock = datetime.strptime(fields.get("time", "").strip().lower(), "%I:%M%p")
            when = day.replace(hour=clock.hour, minute=clock.minute, tzinfo=timezone.utc).timestamp()
        except ValueError:
            pass
        out.append({"title": fields.get("title", "").strip(), "impact": fields.get("impact"), "time": when,
                    "forecast": fields.get("forecast") or None, "previous": fields.get("previous") or None,
                    "actual": fields.get("actual") or None})
    return out


# --------------------------------------------------------------------------- scoring

def _has(text: str, phrase: str) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", text) is not None


def score(title: str, sources: int = 1, squawk: bool = False) -> dict:
    """Impact from 0 to 10, its topics and the markets it moves."""
    text = title.lower()
    hits = []
    for name, (phrases, weight, markets) in TOPICS.items():
        if any(_has(text, phrase) for phrase in phrases):
            hits.append((weight, name, markets))
    hits.sort(reverse=True)
    value = 0.0
    if hits:
        value += hits[0][0]
        value += sum(weight for weight, _n, _m in hits[1:3]) * 0.5
    urgent = any(_has(text, word) for word in URGENT)
    if urgent:
        value += 2.0
    if squawk and hits:
        value += 1.0
    value += min(2.0, max(0, sources - 1) * 1.0)
    markets = sorted({root for _w, _n, roots in hits for root in roots}, key=ROOTS.index)
    return {"score": round(min(10.0, value), 1), "topics": [name for _w, name, _m in hits], "markets": markets, "urgent": urgent}


def _words(title: str) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9%.]+", title.lower()) if len(word) > 2}


def same_story(a: str, b: str) -> bool:
    left, right = _words(a), _words(b)
    if not left or not right:
        return False
    return len(left & right) / min(len(left), len(right)) >= SAME_STORY


def merge(stories: list[dict], items: list[dict], now: float) -> list[dict]:
    """New items join the story they repeat (within 6 hours) or start a new one. Older than KEEP_SECONDS are dropped."""
    stories = [s for s in stories if now - float(s.get("first") or now) <= KEEP_SECONDS]
    for item in items:
        stamp = item.get("published") or now
        if now - stamp > KEEP_SECONDS or stamp - now > 3600:
            continue
        found = next((s for s in stories if abs(float(s["first"]) - stamp) <= 6 * 3600 and same_story(s["title"], item["title"])), None)
        if found is None:
            stories.append({"id": f"{int(stamp)}-{hashlib.sha1(item['title'].encode('utf-8')).hexdigest()[:8]}", "title": item["title"], "link": item.get("link"),
                            "first": stamp, "sources": [item["source"]], "squawk": bool(item.get("squawk"))})
            continue
        if item["source"] not in found["sources"]:
            found["sources"].append(item["source"])
        if stamp < float(found["first"]):
            found["first"] = stamp
            found["title"], found["link"] = item["title"], item.get("link") or found.get("link")
        found["squawk"] = found["squawk"] or bool(item.get("squawk"))
    for story in stories:
        story.update(score(story["title"], len(story["sources"]), story["squawk"]))
    stories.sort(key=lambda s: -float(s["first"]))
    return stories


# --------------------------------------------------------------------------- the market's reaction

def candles(root: str) -> list[tuple[float, float, float, float]]:
    """(epoch, high, low, close) of the desk's 1-minute alert candles for this market, the last two months."""
    from futuresfund.chart_feed import _archive_dir

    folder = _archive_dir()
    files = sorted(folder.glob(f"{root}_*.jsonl"))[-2:]
    stamp = tuple((str(p), p.stat().st_mtime) for p in files)
    cached = _CANDLES.get(root)
    if cached and cached[0] == stamp:
        return cached[1]
    rows = []
    for path in files:
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    row = json.loads(line)
                    rows.append((float(row["epoch"]) / 1000, float(row["h"]), float(row["l"]), float(row["c"])))
                except (ValueError, KeyError, TypeError):
                    continue
        except OSError:
            continue
    rows.sort()
    _CANDLES[root] = (stamp, rows)
    return rows


def _close_at(rows: list, epoch: float) -> float | None:
    """The close of the last minute that ended by this time (the candle starting a minute before it)."""
    from bisect import bisect_right

    i = bisect_right(rows, (epoch - 60, float("inf"))) - 1
    if i < 0 or epoch - 60 - rows[i][0] > 300:
        return None
    return rows[i][3]


def normal_move(rows: list, minutes: int, until: float) -> float | None:
    """The median absolute move over this many minutes in the three days before `until`."""
    from bisect import bisect_left

    window = rows[bisect_left(rows, (until - 3 * 86400,)):bisect_left(rows, (until,))]
    if len(window) < minutes * 20:
        return None
    moves = [abs(window[i][3] - window[i - minutes][3]) for i in range(minutes, len(window), minutes)]
    moves = [m for m in moves if m > 0]
    return statistics.median(moves) if moves else None


def reaction(stamp: float, rows: list) -> dict | None:
    """The move 5, 15 and 30 minutes after a story, in points and in normal 15-minute moves."""
    start = _close_at(rows, stamp)
    if start is None:
        return None
    norm = normal_move(rows, 15, stamp)
    out = {}
    for minutes in (5, 15, 30):
        end = _close_at(rows, stamp + minutes * 60)
        if end is None:
            continue
        move = end - start
        out[str(minutes)] = {"points": round(move, 2), "x": round(abs(move) / norm, 1) if norm else None}
    return out or None


def big_moves(root: str, rows: list, since: float) -> list[dict]:
    """5-minute moves at least BIG_MOVE times the normal 5-minute move, after `since`."""
    found = []
    norm_cache: dict[int, float | None] = {}
    last_end = 0.0
    for i in range(5, len(rows)):
        stamp = rows[i][0]
        if stamp < since or stamp - rows[i - 5][0] > 600 or stamp <= last_end:
            continue
        hour = int(stamp // 3600)
        if hour not in norm_cache:
            norm_cache[hour] = normal_move(rows, 5, stamp - 300)
        norm = norm_cache[hour]
        move = rows[i][3] - rows[i - 5][3]
        if norm and abs(move) >= BIG_MOVE * norm:
            # Follow the move up to 15 more minutes and keep its furthest close, so the size reported is the whole move.
            base, sign, best = rows[i - 5][3], 1 if move > 0 else -1, i
            for k in range(i + 1, min(len(rows), i + 16)):
                if rows[k][0] - rows[k - 1][0] > 300:
                    break
                if (rows[k][3] - base) * sign > (rows[best][3] - base) * sign:
                    best = k
            whole = rows[best][3] - base
            found.append({"root": root, "start": rows[i - 5][0] + 60, "end": rows[best][0] + 60, "points": round(whole, 2),
                          "x": round(abs(whole) / norm, 1)})
            last_end = rows[best][0] + 15 * 60
    return found


# --------------------------------------------------------------------------- alerts

def _post(board, text: str) -> None:
    if board is None:
        return
    try:
        board.post("Portfolio Manager", text, kind="report", channel="headquarters")
    except Exception:
        traceback.print_exc()


def _email(subject: str, body: str) -> None:
    try:
        from futuresfund import notifications

        state = notifications._state()
        to, result = notifications._send("market_news", subject, body)
        notifications._remember_sent(state, "market_news", subject, to, result, 1)
        notifications._save_state(state)
    except Exception:
        traceback.print_exc()


def _et(stamp: float) -> str:
    return datetime.fromtimestamp(stamp, ET).strftime("%a %b %d %H:%M ET")


def _move_words(moves: dict) -> str:
    parts = []
    for root in ROOTS:
        r = (moves or {}).get(root) or {}
        last = r.get("30") or r.get("15") or r.get("5")
        if last:
            span = "30" if r.get("30") else "15" if r.get("15") else "5"
            parts.append(f"{root} {last['points']:+.2f} in {span} min" + (f" ({last['x']}x normal)" if last.get("x") else ""))
    return "; ".join(parts)


def day_range(rows: list, until: float | None = None) -> float | None:
    """The normal day-session range of a market: the median high-to-low of its last DAY_RANGE_SESSIONS day sessions
    (09:30 to 16:00 New York) in the 1-minute candles, before `until`. None with fewer than five sessions."""
    highs: dict = {}
    for stamp, high, low, _close in rows:
        if until is not None and stamp >= until:
            break
        when = datetime.fromtimestamp(stamp, ET)
        minute = when.hour * 60 + when.minute
        if when.weekday() >= 5 or not (570 <= minute < 960):
            continue
        day = when.date()
        top, bottom = highs.get(day, (high, low))
        highs[day] = (max(top, high), min(bottom, low))
    ranges = [top - bottom for _day, (top, bottom) in sorted(highs.items())[-DAY_RANGE_SESSIONS:] if top > bottom]
    return statistics.median(ranges) if len(ranges) >= 5 else None


def _day_key(stamp: float) -> str:
    return datetime.fromtimestamp(stamp, ET).strftime("%Y-%m-%d")


def _room(state: dict, kind: str, now: float) -> bool:
    """Whether another email of this kind may go out today (EMAILS_A_DAY)."""
    count = (state.get("emailed") or {}).get(_day_key(now), {}).get(kind, 0)
    return count < EMAILS_A_DAY


def _count(state: dict, kind: str, now: float) -> None:
    emailed = state.get("emailed") or {}
    today = _day_key(now)
    emailed = {day: kinds for day, kinds in emailed.items() if day >= _day_key(now - 7 * 86400)}
    emailed.setdefault(today, {})
    emailed[today][kind] = emailed[today].get(kind, 0) + 1
    state["emailed"] = emailed


def large_move(move: dict, ranges: dict) -> bool:
    """A move worth an email: EMAIL_MOVE_X times a normal 5-minute move and EMAIL_MOVE_SHARE of a normal day range."""
    normal = ranges.get(move.get("root"))
    return bool(normal) and float(move.get("x") or 0) >= EMAIL_MOVE_X and abs(float(move.get("points") or 0)) >= EMAIL_MOVE_SHARE * normal


def news_moved(story: dict, ranges: dict) -> list[str]:
    """The markets a story moved at least EMAIL_NEWS_SHARE of a normal day range within 30 minutes, with the move."""
    out = []
    for root in ROOTS:
        normal = ranges.get(root)
        after = (story.get("moves") or {}).get(root) or {}
        if not normal:
            continue
        biggest = max((abs(float((after.get(span) or {}).get("points") or 0)), span) for span in ("5", "15", "30"))
        if biggest[0] >= EMAIL_NEWS_SHARE * normal:
            point = after[biggest[1]]["points"]
            out.append(f"{root} {point:+.2f} in {biggest[1]} min ({biggest[0] / normal:.0%} of a normal day)")
    return out


def alerts(state: dict, now: float, board=None, rows: dict | None = None) -> list[str]:
    """Post and email only what really moved the market: large moves (one email for moves in several markets at once)
    and stories the market moved a large way on, at most EMAILS_A_DAY of each a day. The 15 minutes before a
    high-impact US event are posted to headquarters, not emailed. Returns the subjects sent."""
    sent = set(state.get("alerted") or [])
    subjects = []
    if rows is None:
        rows = {root: candles(root) for root in ROOTS}
    ranges = {root: day_range(rows.get(root) or [], now) for root in ROOTS}
    # Large moves, oldest first, grouped when they start within GROUP_SECONDS of each other.
    fresh = [m for m in state.get("moves") or [] if f"move:{m['root']}:{int(m['start'])}" not in sent and now - float(m["end"]) <= 1800]
    groups: list[list[dict]] = []
    for move in sorted(fresh, key=lambda m: float(m["start"])):
        if not large_move(move, ranges):
            continue
        if groups and float(move["start"]) - float(groups[-1][0]["start"]) <= GROUP_SECONDS:
            groups[-1].append(move)
        else:
            groups.append([move])
    for group in groups:
        keys = [f"move:{m['root']}:{int(m['start'])}" for m in group]
        # A market that joins a move already emailed in the last GROUP_SECONDS is part of that email.
        recent = [k for k in sent if k.startswith("move:") and 0 <= float(group[0]["start"]) - int(k.rsplit(":", 1)[1]) <= GROUP_SECONDS]
        sent.update(keys)
        if recent or not _room(state, "move", now):
            continue
        lead = max(group, key=lambda m: abs(float(m["points"])) / (ranges.get(m["root"]) or 1))
        stories = []
        for m in group:
            for story in m.get("stories") or []:
                if story["title"] not in [s["title"] for s in stories]:
                    stories.append(story)
        news = "; ".join(f"{s['title']} ({', '.join(s['sources'])})" for s in stories[:5]) or "no story found in the 15 minutes before it"
        parts = [f"{m['root']} {float(m['points']):+.2f} points ({abs(float(m['points'])) / ranges[m['root']]:.0%} of a normal day, {m['x']}x a normal 5 minutes)" for m in group]
        subject = f"Large move: {lead['root']} {float(lead['points']):+.2f} points ({abs(float(lead['points'])) / ranges[lead['root']]:.0%} of a normal day)"
        body = (f"From {_et(min(float(m['start']) for m in group))} to {_et(max(float(m['end']) for m in group))}: " + "; ".join(parts)
                + f".\n\nNews before it: {news}")
        _post(board, f"{subject}. {'; '.join(parts)}. News before it: {news}")
        _email(subject, body)
        _count(state, "move", now)
        subjects.append(subject)
    # News the market moved on.
    for story in state.get("stories") or []:
        key = f"story:{story['id']}"
        first = float(story["first"])
        if key in sent or story.get("score", 0) < EMAIL_NEWS_SCORE or now - first > EMAIL_NEWS_WAIT:
            continue
        moved = news_moved(story, ranges)
        if not moved:
            continue
        sent.add(key)
        # A large move already emailed from the 15 minutes before the story to 45 minutes after it carries the story.
        covered = any(k.startswith("move:") and -GROUP_SECONDS <= int(k.rsplit(":", 1)[1]) - first <= 45 * 60 for k in sent)
        if covered or not _room(state, "news", now):
            continue
        subject = f"News moved the market: {story['title'][:90]}"
        body = (f"{story['title']}\n\n{_et(first)} · {', '.join(story['sources'])} · topics: {', '.join(story['topics'])}\n"
                f"{story.get('link') or ''}\n\nAfter it: {'; '.join(moved)}.")
        _post(board, f"News moved the market: {story['title']} ({', '.join(story['sources'])}). After it: {'; '.join(moved)}.")
        _email(subject, body)
        _count(state, "news", now)
        subjects.append(subject)
    # Coming high-impact US events: a headquarters post only.
    for event in state.get("calendar") or []:
        when = event.get("time")
        key = f"event:{event['title']}:{when}"
        if event.get("impact") != "High" or not when or key in sent or not (0 <= when - now <= CALENDAR_WARN_SECONDS):
            continue
        sent.add(key)
        detail = ", ".join(f"{k} {event[k]}" for k in ("forecast", "previous") if event.get(k))
        _post(board, f"High-impact US event in {int((when - now) // 60)} minutes: {event['title']} ({_et(when)}){'; ' + detail if detail else ''}. Expect a fast move in NQ, ES and GC.")
    state["alerted"] = sorted(sent)[-3000:]
    return subjects


# --------------------------------------------------------------------------- one poll and the loop

def poll(board=None, get=None, now: float | None = None) -> dict:
    """Read the feeds that are due, merge and score, measure the reaction, find big moves, and alert."""
    get = get or _http_get
    now = time.time() if now is None else now
    with _LOCK:
        state = _load()
        fetched = state.get("fetched") or {}
        errors = state.get("errors") or {}
        items = []
        for feed in FEEDS:
            key = feed["url"]
            back_off = float((errors.get(key) or {}).get("until") or 0)
            if now - float(fetched.get(key) or 0) < feed["every"] or now < back_off:
                continue
            try:
                found = parse_feed(get(feed["url"]), feed["name"])
                for item in found:
                    item["squawk"] = bool(feed.get("squawk"))
                items += found
                fetched[key] = now
                errors.pop(key, None)
            except Exception as error:
                # A refused or failed feed waits longer each time, up to an hour (FinancialJuice answers 429 to fast polls).
                tries = int((errors.get(key) or {}).get("tries") or 0) + 1
                errors[key] = {"name": feed["name"], "error": str(error)[:160], "tries": tries, "until": now + min(3600, 120 * 2 ** tries), "at": now}
        if now - float(fetched.get(CALENDAR_URL) or 0) >= CALENDAR_EVERY:
            try:
                state["calendar"] = parse_calendar(get(CALENDAR_URL))
                fetched[CALENDAR_URL] = now
            except Exception as error:
                errors[CALENDAR_URL] = {"name": "ForexFactory calendar", "error": str(error)[:160], "at": now}
        state["fetched"], state["errors"] = fetched, errors
        stories = merge(state.get("stories") or [], items, now)
        rows = {root: candles(root) for root in ROOTS}
        for story in stories:
            if story.get("score", 0) < 3:
                continue
            done = story.get("moves") or {}
            if all("30" in (done.get(root) or {}) for root in story["markets"] or ROOTS):
                continue
            story["moves"] = {root: reaction(float(story["first"]), rows[root]) for root in ROOTS if rows[root]}
        state["stories"] = stories[:600]
        moves = [m for m in state.get("moves") or [] if now - float(m["end"]) <= KEEP_SECONDS]
        seen = {(m["root"], int(m["start"])) for m in moves}
        since = max([float(m["end"]) for m in moves] + [now - 6 * 3600])
        for root in ROOTS:
            for move in big_moves(root, rows[root], since - 3600):
                if (root, int(move["start"])) in seen:
                    continue
                move["stories"] = [{"title": s["title"], "sources": s["sources"], "score": s.get("score")}
                                   for s in stories if move["start"] - 15 * 60 <= float(s["first"]) <= move["end"]][:5]
                moves.append(move)
        state["moves"] = sorted(moves, key=lambda m: -float(m["start"]))[:200]
        state["polled_at"] = now
        alerts(state, now, board, rows)
        _save(state)
        return state


def topic_impact(stories: list[dict]) -> list[dict]:
    """How far each topic moved the market: the average 15-minute move after its stories, in normal moves."""
    out = []
    for name in TOPICS:
        values = []
        for story in stories:
            if name not in (story.get("topics") or []):
                continue
            for root in story.get("markets") or []:
                x = (((story.get("moves") or {}).get(root) or {}).get("15") or {}).get("x")
                if x is not None:
                    values.append(x)
        if values:
            out.append({"topic": name, "stories": len(values), "average_x": round(sum(values) / len(values), 2), "max_x": max(values)})
    return sorted(out, key=lambda row: -row["average_x"])


def view(limit: int = 150) -> dict:
    state = _load()
    now = time.time()
    stories = state.get("stories") or []
    calendar = sorted([e for e in state.get("calendar") or [] if e.get("time") and e["time"] >= now - 6 * 3600], key=lambda e: e["time"])
    return {
        "polled_at": state.get("polled_at"),
        "stories": stories[:limit],
        "moves": (state.get("moves") or [])[:50],
        "calendar": calendar[:40],
        "topics": topic_impact(stories),
        "errors": [dict(name=v.get("name"), error=v.get("error")) for v in (state.get("errors") or {}).values()],
        "alert_score": ALERT_SCORE, "big_move": BIG_MOVE,
        "sources": sorted({feed["name"] for feed in FEEDS} | {"ForexFactory calendar"}),
    }


def supervise(board=None) -> None:
    """Poll every minute in the background. One loop for the desk."""
    if _RUNNING["on"]:
        return
    _RUNNING["on"] = True

    def loop():
        while True:
            try:
                poll(board)
            except Exception:
                traceback.print_exc()
            time.sleep(POLL_SECONDS)

    threading.Thread(target=loop, daemon=True, name="market-news").start()
