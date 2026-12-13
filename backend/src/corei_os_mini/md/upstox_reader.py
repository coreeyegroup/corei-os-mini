"""Upstox market-data reader: the same line protocol as the MT5 reader (--stream), so the
collector treats both alike.

stdin, first line: {"token": "...", "api_base": "https://api.upstox.com", "symbols": [instrument keys],
                    "heartbeat_seconds": 5, "poll_ms": 1000}
then commands: {"cmd": "subscribe"|"unsubscribe", "symbols": [...]}, {"cmd": "history", "id", "symbol",
               "timeframe", "from", "to"}, {"cmd": "stop"}.
stdout, one JSON object per line: connected, q (quote), subscribed, hb, bars, history_error, symbol_error, failed,
stopped.

Quotes come from GET /v2/market-quote/quotes (best bid/ask from depth, last price, volume), polled once a
second for up to 500 instrument keys per call (Upstox allows 50 requests/s). A quote is emitted only when
it changed. The source time (`st`) is the exchange's last-trade time and is sent only when a new trade happened
(last price or day volume changed): a quote whose bid/ask moved without a trade still carries the old trade time,
and measuring latency from it reported minutes of false delay. A key Upstox rejects (HTTP 400, e.g. a misspelt
index) is found by asking for each key alone, reported once as `symbol_error`, and left out of the poll until it is
subscribed again, so one bad key no longer stops the prices of every other instrument. Bars come from /v3/historical-candle (and its intraday form for today). Times are UTC; the
token arrives on stdin only and is never printed. Run: python -m corei_os_mini.md.upstox_reader

1.20.0 (DEC-168): "stream" in the first line — AUTO (default) or V3 reads the Upstox V3 WebSocket (md.upstox_stream,
full mode: last trade, best bid/ask, volume) and REST polls as before. The first streamed prices are checked against a
REST snapshot (more than 1% apart on any instrument: the stream is dropped); after `stream_attempts` failed connects
in a row, or a disagreement, the reader announces {"t": "feed", "feed": "UPSTOX_REST_POLL"} and polls instead. The
"connected" line names the feed.
Must never: send orders, or log the access token.
"""
from __future__ import annotations

import json
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

from . import upstox_stream as us

UTC = timezone.utc
FRAMES = {'M1': ('minutes', 1), 'M5': ('minutes', 5), 'M15': ('minutes', 15), 'M30': ('minutes', 30),
          'H1': ('hours', 1), 'H4': ('hours', 4), 'D1': ('days', 1)}
out_lock = threading.Lock()


def span_days(unit: str, interval: int) -> int:
    """Upstox V3 history: the longest date range one request may cover (UDAPI1148 "Invalid date range" beyond it):
    minutes 1-15 one month, minutes above 15 and hours one quarter, days one decade. Kept a little inside each limit."""
    if unit == 'minutes':
        return 28 if interval <= 15 else 88
    if unit == 'hours':
        return 88
    return 3650


def windows(unit: str, interval: int, first: date, last: date) -> list[tuple[date, date]]:
    """The inclusive day ranges [first, last] split so that no request exceeds `span_days` (1.40.4: an H4 backfill
    asked 166 days in one request and was refused)."""
    step, out, lo = span_days(unit, interval), [], first
    while lo <= last:
        hi = min(last, lo + timedelta(days=step - 1))
        out.append((lo, hi))
        lo = hi + timedelta(days=1)
    return out


def emit(message: dict) -> None:
    with out_lock:
        sys.stdout.write(json.dumps(message, separators=(',', ':')) + '\n')
        sys.stdout.flush()


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


class Refused(Exception):
    """The broker answered with an error that retrying now cannot fix (expired login, bad key)."""


class BadRequest(OSError):
    """HTTP 400: the request itself is wrong (typically an instrument key Upstox does not know)."""


class Client:
    def __init__(self, api_base: str, token: str):
        self.base = api_base.rstrip('/').removesuffix('/v2')
        self._auth = 'Bearer ' + token

    def get(self, path: str, params: dict | None = None) -> dict:
        url = self.base + path + ('?' + urllib.parse.urlencode(params, safe='|,') if params else '')
        request = urllib.request.Request(url, headers={'Accept': 'application/json', 'Authorization': self._auth, 'User-Agent': 'COREI-OS-MINI/1.0'})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310 - https base from the connection
                return json.loads(response.read(20_000_000))
        except urllib.error.HTTPError as exc:
            try:
                body = json.loads(exc.read(100_000))
                detail = '; '.join(f"{e.get('errorCode', '')} {e.get('message', '')}".strip() for e in body.get('errors') or [])
            except (ValueError, AttributeError):
                detail = ''
            if exc.code in (401, 403):
                raise Refused(f'Upstox refused the session ({exc.code}{": " + detail if detail else ""}). '
                              'The daily login expired or was revoked: log in at the broker again.') from None
            if exc.code == 400:
                raise BadRequest(f'Upstox HTTP 400{": " + detail if detail else ""}') from None
            raise OSError(f'Upstox HTTP {exc.code}{": " + detail if detail else ""}') from None


def parse_quote(item: dict) -> dict | None:
    """One entry of /v2/market-quote/quotes → bid, ask, last, volume, source time (UTC)."""
    depth = item.get('depth') or {}
    buy, sell = (depth.get('buy') or [{}])[0], (depth.get('sell') or [{}])[0]
    bid, ask = buy.get('price') or None, sell.get('price') or None
    last = item.get('last_price')
    if bid is None and ask is None and last is None:
        return None
    source = None
    ltt = item.get('last_trade_time')
    if ltt and str(ltt).isdigit():
        source = datetime.fromtimestamp(int(ltt) / 1000, UTC)
    elif item.get('timestamp'):
        try:
            source = datetime.fromisoformat(str(item['timestamp'])).astimezone(UTC)
        except ValueError:
            source = None
    out = {'b': bid, 'a': ask, 'l': last, 'v': item.get('volume'), 'st': source.isoformat() if source else None}
    # 1.29.0: the full visible book (5 levels on Upstox) for liquidity risk; price, quantity, orders per level, best first
    lv = lambda side: [[x.get('price'), x.get('quantity'), x.get('orders')] for x in (depth.get(side) or []) if x.get('price') and x.get('quantity')]
    book = {'b': lv('buy'), 's': lv('sell')}
    if book['b'] or book['s']:
        out['d'] = book
    return out


class Reader:
    def __init__(self, request: dict):
        self.client = Client(request.get('api_base') or 'https://api.upstox.com', request['token'])
        self.symbols: set[str] = set(request.get('symbols') or [])
        self.heartbeat = float(request.get('heartbeat_seconds') or 5)
        self.poll = max(0.5, float(request.get('poll_ms') or 1000) / 1000)
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.last: dict[str, tuple] = {}
        self.books: dict[str, dict] = {}   # last order book sent per key (1.29.0)
        self.traded: dict[str, tuple] = {}
        self.rejected: dict[str, str] = {}   # key -> Upstox's reason; skipped until subscribed again
        self.seq = 0
        self.mode = str(request.get('stream') or 'AUTO').upper()          # AUTO | V3 | REST
        self.stream_attempts = max(1, int(request.get('stream_attempts') or 5))
        self.ws: us.WebSocket | None = None
        self.ws_lock = threading.Lock()
        self.beat = time.monotonic()

    # ----- commands -----
    def commands(self) -> None:
        for raw in sys.stdin:
            try:
                m = json.loads(raw)
            except ValueError:
                continue
            cmd = m.get('cmd')
            if cmd == 'stop':
                self.stop.set()
                return
            if cmd in ('subscribe', 'unsubscribe'):
                with self.lock:
                    (self.symbols.update if cmd == 'subscribe' else self.symbols.difference_update)(m.get('symbols') or [])
                    for key in m.get('symbols') or []:
                        self.rejected.pop(key, None)   # subscribing again (or dropping) clears the rejection
                    emit({'t': 'subscribed', 'symbols': sorted(self.symbols)})
                self.stream_send('sub' if cmd == 'subscribe' else 'unsub', list(m.get('symbols') or []))
            elif cmd == 'history':
                threading.Thread(target=self.history, args=(m,), daemon=True).start()
        self.stop.set()

    def history(self, m: dict) -> None:
        try:
            unit, interval = FRAMES[m['timeframe']]
            start = datetime.fromisoformat(m['from']).replace(tzinfo=UTC)
            end = datetime.fromisoformat(m['to']).replace(tzinfo=UTC)
            key = urllib.parse.quote(m['symbol'], safe='')
            candles = []
            if start.date() < date.today():
                to_day = min(end.date(), date.today() - timedelta(days=1))
                for lo, hi in windows(unit, interval, start.date(), to_day):   # 1.40.4: Upstox caps each request's range
                    data = self.client.get(f'/v3/historical-candle/{key}/{unit}/{interval}/{hi.isoformat()}/{lo.isoformat()}')
                    candles += (data.get('data') or {}).get('candles') or []
            if end.date() >= date.today() and unit != 'days':
                data = self.client.get(f'/v3/historical-candle/intraday/{key}/{unit}/{interval}')
                candles += (data.get('data') or {}).get('candles') or []
            bars = []
            for c in candles:
                t = datetime.fromisoformat(c[0]).astimezone(UTC)
                if start <= t < end:
                    bars.append({'t': t.isoformat(), 'o': c[1], 'h': c[2], 'l': c[3], 'c': c[4], 'v': c[5] if len(c) > 5 else None})
            bars = sorted({b['t']: b for b in bars}.values(), key=lambda b: b['t'])   # one bar per time across windows
            emit({'t': 'bars', 'id': m.get('id'), 'bars': bars})
        except (KeyError, ValueError, OSError, Refused) as exc:
            emit({'t': 'history_error', 'id': m.get('id'), 'msg': f'{type(exc).__name__}: {exc}'[:300]})

    # ----- quotes -----
    def isolate(self, keys: list[str]) -> list[str]:
        """After a 400 on a batch: ask for each key alone; report and set aside the ones Upstox rejects.
        Returns the keys still good."""
        good = []
        for key in keys:
            try:
                self.client.get('/v2/market-quote/quotes', {'instrument_key': key})
                good.append(key)
            except BadRequest as exc:
                self.rejected[key] = str(exc)
                emit({'t': 'symbol_error', 's': key, 'msg': f'{exc} (instrument key {key!r} rejected; left out until it is fixed)'[:300]})
        return good

    def fetch(self, keys: list[str]) -> dict:
        found: dict[str, dict] = {}
        for i in range(0, len(keys), 500):
            chunk = keys[i:i + 500]
            try:
                data = self.client.get('/v2/market-quote/quotes', {'instrument_key': ','.join(chunk)}).get('data') or {}
            except BadRequest:
                chunk = self.isolate(chunk)
                if not chunk:
                    continue
                data = self.client.get('/v2/market-quote/quotes', {'instrument_key': ','.join(chunk)}).get('data') or {}
            for item in data.values():
                key = item.get('instrument_token') or ''
                q = parse_quote(item)
                if key and q:
                    found[key.replace(':', '|', 1) if '|' not in key else key] = q
        return found

    # ----- publishing (stream and polling alike) -----
    def publish(self, quotes: dict) -> None:
        rx = now_iso()
        for key, q in quotes.items():
            sig = (q['b'], q['a'], q['l'], q['v'])
            book = q.pop('d', None)
            fresh_book = book is not None and self.books.get(key) != book   # 1.29.0: order-book depth for liquidity risk
            if fresh_book:
                self.books[key] = book
            if self.last.get(key) == sig:
                if fresh_book:   # the book moved but not the top: depth alone
                    emit({'t': 'dp', 's': key, 'd': book, 'rx': rx})
                continue
            if fresh_book:
                q = {**q, 'd': book}
            self.last[key] = sig
            trade = (q['l'], q['v'])
            if self.traded.get(key) in (None, trade):
                q = {**q, 'st': None}   # first sight or no new trade: the trade time may be old
            self.traded[key] = trade
            self.seq += 1
            emit({'t': 'q', 's': key, **q, 'rx': rx, 'n': self.seq})

    def heartbeat_due(self) -> None:
        if time.monotonic() - self.beat >= self.heartbeat:
            self.beat = time.monotonic()
            emit({'t': 'hb', 'utc_now': now_iso()})

    # ----- V3 stream (1.20.0) -----
    def stream_send(self, method: str, keys: list[str]) -> None:
        with self.ws_lock:
            if self.ws is None or not keys:
                return
            try:
                for i in range(0, len(keys), 1500):            # Upstox: up to 1500 instruments per full-mode subscription
                    self.ws.send_binary(us.request_frame(method, keys[i:i + 1500], 'full'))
            except OSError as exc:
                emit({'t': 'error', 'msg': f'stream: {exc}'[:300]})

    def cross_check(self, quotes: dict) -> str | None:
        """The stream's first prices against one REST snapshot: a decoding or mapping fault must not reach decisions."""
        keys = sorted(quotes)[:50]
        rest = self.fetch(keys)
        for key in keys:
            a, b = quotes[key].get('l'), (rest.get(key) or {}).get('l')
            if a and b and abs(a - b) / b > 0.01:
                return f'the V3 stream disagrees with REST on {key} ({a} vs {b}); polling instead'
        return None

    def stream(self) -> int | str:
        """Stream until stopped (0), refused (4), or a reason to fall back to polling (str)."""
        failures, checked, ever = 0, False, False
        while not self.stop.is_set():
            try:
                ws = us.WebSocket.connect(us.authorize(self.client), timeout=10)
            except Refused as exc:
                emit({'t': 'error', 'msg': str(exc)})
                emit({'t': 'disconnected'})
                return 4
            except OSError as exc:
                failures += 1
                if not ever or failures >= self.stream_attempts:   # never up: poll at once rather than wait without prices
                    return f'the V3 stream is unavailable ({exc}); polling instead'
                emit({'t': 'error', 'msg': f'stream: {exc}'[:300]})
                self.stop.wait(min(30, 2 ** failures))
                continue
            ever = True
            ws.sock.settimeout(1.0)
            with self.ws_lock:
                self.ws = ws
            with self.lock:
                keys = sorted(k for k in self.symbols if k not in self.rejected)
            self.stream_send('sub', keys)
            try:
                while not self.stop.is_set():
                    try:
                        message = ws.recv()
                    except socket.timeout:
                        message = b''
                    if message is None:
                        raise OSError('Upstox closed the stream')
                    if message:
                        frame = us.decode(message)
                        with self.lock:
                            wanted = set(self.symbols)
                        quotes = {k: q for k, f in frame['feeds'].items() if k in wanted and (q := us.to_quote(f))}
                        if quotes and not checked:
                            problem = self.cross_check(quotes)
                            if problem:
                                return problem
                            checked = True
                        if quotes:
                            self.publish(quotes)
                        failures = 0
                    self.heartbeat_due()
            except Refused as exc:
                emit({'t': 'error', 'msg': str(exc)})
                emit({'t': 'disconnected'})
                return 4
            except (OSError, ValueError) as exc:
                failures += 1
                if failures >= self.stream_attempts:
                    return f'the V3 stream keeps failing ({exc}); polling instead'
                emit({'t': 'error', 'msg': f'stream: {exc}'[:300]})
                self.stop.wait(min(30, 2 ** failures))
            finally:
                with self.ws_lock:
                    self.ws = None
                ws.close()
        return 0

    def run(self) -> int:
        try:
            with self.lock:
                keys = sorted(self.symbols)
            self.fetch(keys[:1]) if keys else self.client.get('/v2/user/profile')   # a bad key is set aside, not a failed login
        except Refused as exc:
            emit({'t': 'failed', 'attempts': [{'host': 'api.upstox.com', 'port': 443, 'ok': False, 'error': str(exc), 'refused': True}]})
            return 3
        except OSError as exc:
            emit({'t': 'failed', 'attempts': [{'host': 'api.upstox.com', 'port': 443, 'ok': False, 'error': f'TimeoutException: {exc}'}]})
            return 3
        utc = now_iso()
        streaming = self.mode in ('AUTO', 'V3')
        emit({'t': 'connected', 'host': 'api.upstox.com', 'port': 443, 'server_time': utc, 'utc_now': utc, 'client_build': None,
              'feed': 'UPSTOX_V3_STREAM' if streaming else 'UPSTOX_REST_POLL'})
        emit({'t': 'subscribed', 'symbols': sorted(self.symbols)})
        threading.Thread(target=self.commands, daemon=True).start()
        if streaming:
            result = self.stream()
            if isinstance(result, int):
                if result == 0:
                    emit({'t': 'stopped'})
                return result
            emit({'t': 'error', 'msg': result[:300]})
            emit({'t': 'feed', 'feed': 'UPSTOX_REST_POLL', 'reason': result[:300]})
        errors = 0
        while not self.stop.is_set():
            started = time.monotonic()
            with self.lock:
                keys = sorted(k for k in self.symbols if k not in self.rejected)
            if keys:
                try:
                    quotes = self.fetch(keys)
                    errors = 0
                except Refused as exc:
                    emit({'t': 'error', 'msg': str(exc)})
                    emit({'t': 'disconnected'})
                    return 4
                except OSError as exc:
                    errors += 1
                    emit({'t': 'error', 'msg': str(exc)[:300]})
                    if errors >= 10:
                        emit({'t': 'disconnected'})
                        return 4
                    self.stop.wait(min(30, 2 ** errors))
                    continue
                self.publish(quotes)
            self.heartbeat_due()
            self.stop.wait(max(0.0, self.poll - (time.monotonic() - started)))
        emit({'t': 'stopped'})
        return 0


def main() -> int:
    first = sys.stdin.readline()
    try:
        request = json.loads(first)
        request['token']
    except (ValueError, KeyError, TypeError):
        emit({'t': 'failed', 'attempts': [{'error': 'Bad request: expected the session token on stdin.'}]})
        return 2
    reader = Reader(request)
    request.clear()
    return reader.run()


if __name__ == '__main__':
    sys.exit(main())
