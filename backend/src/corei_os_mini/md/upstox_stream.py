"""Upstox V3 market-data stream: protobuf frames and a WebSocket client, with nothing beyond the standard library.

Why it exists: Phase 5a (S-1.2, DEC-168). The Upstox reader polled REST quotes once a second; the V3 WebSocket pushes
each trade and depth change as it happens, which is what option and intraday decisions need. Upstox frames are
protobuf (MarketDataFeedV3.proto); adding the protobuf package and a WebSocket library only for this was avoided.
Purpose: decode FeedResponse frames into plain dicts; turn a feed into the reader's quote; build the JSON request
frames (sub / unsub / change_mode, sent as binary); ask Upstox for the authorised stream URL; a minimal RFC 6455 client
(masked client frames, fragments, ping/pong, close).
Responsibilities: the field numbers below are Upstox's (SDK 2.31.0, MarketDataFeedV3.proto); unknown fields are
skipped so a newer proto does not break the stream; a truncated frame raises ValueError.
Must never: print or log the access token or the authorised URL (it carries a one-time code); publish a price it could
not decode; keep a connection open after close.
Dependencies: the standard library. Consumers: md.upstox_reader (stream mode), tests.
Architectural position: market-data adapter, Upstox (Stage 2 connectivity), beside the REST reader it falls back to.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import ssl
import struct
import uuid
from datetime import datetime, timezone
from typing import Iterator
from urllib.parse import urlsplit

AUTHORIZE = '/v3/feed/market-data-feed/authorize'
TYPES = {0: 'initial_feed', 1: 'live_feed', 2: 'market_info'}
MARKET_STATUS = {0: 'PRE_OPEN_START', 1: 'PRE_OPEN_END', 2: 'NORMAL_OPEN', 3: 'NORMAL_CLOSE', 4: 'CLOSING_START', 5: 'CLOSING_END'}
MAX_FRAME = 16 * 1024 * 1024
_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'


# ---------- protobuf wire format ----------

def _varint(buf: bytes, i: int) -> tuple[int, int]:
    shift = result = 0
    while True:
        if i >= len(buf):
            raise ValueError('truncated varint')
        b = buf[i]
        i += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, i
        shift += 7
        if shift > 63:
            raise ValueError('varint too long')


def fields(buf: bytes) -> Iterator[tuple[int, int, object]]:
    """(field number, wire type, value): varint → int, 64-bit → 8 bytes, length-delimited → bytes, 32-bit → 4 bytes."""
    i = 0
    while i < len(buf):
        key, i = _varint(buf, i)
        num, wire = key >> 3, key & 7
        if wire == 0:
            value, i = _varint(buf, i)
        elif wire == 1:
            value, i = buf[i:i + 8], i + 8
        elif wire == 2:
            n, i = _varint(buf, i)
            value, i = buf[i:i + n], i + n
        elif wire == 5:
            value, i = buf[i:i + 4], i + 4
        else:
            raise ValueError(f'unsupported wire type {wire}')
        if i > len(buf):
            raise ValueError('truncated field')
        yield num, wire, value


def _int64(n: int) -> int:
    return n - (1 << 64) if n >= 1 << 63 else n


def _double(raw: object) -> float:
    return struct.unpack('<d', raw)[0]  # type: ignore[arg-type]


def _ltpc(buf: bytes) -> dict:
    out: dict = {}
    for num, wire, val in fields(buf):
        if num == 1 and wire == 1:
            out['ltp'] = _double(val)
        elif num == 2 and wire == 0:
            out['ltt'] = _int64(val)  # type: ignore[arg-type]
        elif num == 3 and wire == 0:
            out['ltq'] = _int64(val)  # type: ignore[arg-type]
        elif num == 4 and wire == 1:
            out['cp'] = _double(val)
    return out


def _quote(buf: bytes) -> dict:
    q: dict = {}
    for num, wire, val in fields(buf):
        if wire == 0 and num in (1, 3):
            q['bid_qty' if num == 1 else 'ask_qty'] = _int64(val)  # type: ignore[arg-type]
        elif wire == 1 and num in (2, 4):
            q['bid' if num == 2 else 'ask'] = _double(val)
    return q


def _market_full(buf: bytes) -> dict:
    out: dict = {}
    for num, wire, val in fields(buf):
        if num == 1 and wire == 2:
            out.update(_ltpc(val))  # type: ignore[arg-type]
        elif num == 2 and wire == 2 and 'bid' not in out and 'ask' not in out:
            levels = [_quote(qv) for qn, qw, qv in fields(val) if qn == 1 and qw == 2]  # type: ignore[arg-type]
            if levels:                        # the best level is the first bidAskQuote
                q = levels[0]
                out.update({k: q.get(k, 0 if k.endswith('qty') else 0.0) for k in ('bid', 'bid_qty', 'ask', 'ask_qty')})
                out['book'] = levels          # 1.29.0: every level, for liquidity risk
        elif num == 6 and wire == 0:
            out['vtt'] = _int64(val)  # type: ignore[arg-type]
        elif num == 7 and wire == 1:
            out['oi'] = _double(val)
    return out


def _feed(buf: bytes) -> dict:
    for num, wire, val in fields(buf):
        if num == 1 and wire == 2:                    # ltpc mode
            return _ltpc(val)  # type: ignore[arg-type]
        if num == 2 and wire == 2:                    # full: marketFF or indexFF
            for fn, fw, fv in fields(val):  # type: ignore[arg-type]
                if fn == 1 and fw == 2:
                    return _market_full(fv)  # type: ignore[arg-type]
                if fn == 2 and fw == 2:
                    for xn, xw, xv in fields(fv):  # type: ignore[arg-type]
                        if xn == 1 and xw == 2:
                            return _ltpc(xv)  # type: ignore[arg-type]
            return {}
        if num == 3 and wire == 2:                    # option_greeks mode: ltpc + first depth
            out: dict = {}
            for gn, gw, gv in fields(val):  # type: ignore[arg-type]
                if gn == 1 and gw == 2:
                    out.update(_ltpc(gv))  # type: ignore[arg-type]
                elif gn == 2 and gw == 2:
                    out.update(_quote(gv))  # type: ignore[arg-type]
            return out
    return {}


def decode(buf: bytes) -> dict:
    """FeedResponse → {'type', 'ts', 'feeds': {instrument key: {...}}, 'segments': {segment: status}}."""
    out: dict = {'type': 'initial_feed', 'ts': None, 'feeds': {}, 'segments': {}}
    for num, wire, val in fields(buf):
        if num == 1 and wire == 0:
            out['type'] = TYPES.get(val, str(val))  # type: ignore[arg-type]
        elif num == 2 and wire == 2:
            key, feed = '', b''
            for en, ew, ev in fields(val):  # type: ignore[arg-type]
                if en == 1 and ew == 2:
                    key = ev.decode()  # type: ignore[union-attr]
                elif en == 2 and ew == 2:
                    feed = ev  # type: ignore[assignment]
            if key:
                out['feeds'][key] = _feed(feed)
        elif num == 3 and wire == 0:
            out['ts'] = _int64(val)  # type: ignore[arg-type]
        elif num == 4 and wire == 2:
            for sn, sw, sv in fields(val):  # type: ignore[arg-type]
                if sn == 1 and sw == 2:       # segmentStatus map entry
                    seg, status = '', None
                    for kn, kw, kv in fields(sv):  # type: ignore[arg-type]
                        if kn == 1 and kw == 2:
                            seg = kv.decode()  # type: ignore[union-attr]
                        elif kn == 2 and kw == 0:
                            status = MARKET_STATUS.get(kv, str(kv))  # type: ignore[arg-type]
                    if seg:
                        out['segments'][seg] = status or 'PRE_OPEN_START'   # proto3: 0 is not sent
    return out


def to_quote(feed: dict) -> dict | None:
    """The reader's quote: bid, ask, last, volume (today), source time = the last trade's time (UTC)."""
    last = feed.get('ltp') or None
    bid, ask = feed.get('bid') or None, feed.get('ask') or None
    if last is None and bid is None and ask is None:
        return None
    ltt = feed.get('ltt') or 0
    st = datetime.fromtimestamp(ltt / 1000, timezone.utc).isoformat() if ltt > 0 else None
    out = {'b': bid, 'a': ask, 'l': last, 'v': feed.get('vtt'), 'st': st}
    book = feed.get('book') or []
    if book:   # 1.29.0: [[price, quantity, orders], …] per side, best first
        out['d'] = {'b': [[x['bid'], x.get('bid_qty'), None] for x in book if x.get('bid') and x.get('bid_qty')],
                    's': [[x['ask'], x.get('ask_qty'), None] for x in book if x.get('ask') and x.get('ask_qty')]}
    return out


def request_frame(method: str, keys: list[str], mode: str = 'full') -> bytes:
    """sub / unsub / change_mode; Upstox wants it as a binary frame."""
    data: dict = {'instrumentKeys': list(keys)}
    if method != 'unsub':
        data = {'mode': mode, **data}
    return json.dumps({'guid': uuid.uuid4().hex, 'method': method, 'data': data}, separators=(',', ':')).encode()


def authorize(client) -> str:
    """The one-time stream URL for this login (GET /v3/feed/market-data-feed/authorize)."""
    data = (client.get(AUTHORIZE) or {}).get('data') or {}
    url = data.get('authorizedRedirectUri') or data.get('authorized_redirect_uri')
    if not url:
        raise OSError('Upstox gave no stream URL')
    return url


# ---------- WebSocket (RFC 6455, client side) ----------

class WebSocket:
    def __init__(self, sock: socket.socket):
        self.sock = sock
        self.closed = False

    @classmethod
    def connect(cls, url: str, timeout: float = 10.0, headers: dict | None = None) -> 'WebSocket':
        u = urlsplit(url)
        if u.scheme not in ('ws', 'wss'):
            raise OSError(f'not a WebSocket URL ({u.scheme})')
        port = u.port or (443 if u.scheme == 'wss' else 80)
        raw = socket.create_connection((u.hostname, port), timeout=timeout)
        sock: socket.socket = ssl.create_default_context().wrap_socket(raw, server_hostname=u.hostname) if u.scheme == 'wss' else raw
        key = base64.b64encode(os.urandom(16)).decode()
        path = (u.path or '/') + (f'?{u.query}' if u.query else '')
        extra = ''.join(f'{k}: {v}\r\n' for k, v in (headers or {}).items())
        sock.sendall((f'GET {path} HTTP/1.1\r\nHost: {u.hostname}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                      f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nUser-Agent: COREI-OS-MINI/1.0\r\n{extra}\r\n').encode())
        head = b''
        while b'\r\n\r\n' not in head:
            chunk = sock.recv(4096)
            if not chunk:
                sock.close()
                raise OSError('the stream closed during the handshake')
            head += chunk
            if len(head) > 65536:
                sock.close()
                raise OSError('handshake answer too long')
        status = head.split(b'\r\n', 1)[0].decode(errors='replace')
        accept = base64.b64encode(hashlib.sha1((key + _GUID).encode()).digest()).decode().lower()
        if ' 101 ' not in status + ' ' or f'sec-websocket-accept: {accept}' not in head.decode(errors='replace').lower():
            sock.close()
            raise OSError(f'stream refused ({status.strip()[:80]})')
        ws = cls(sock)
        ws._pending = head.split(b'\r\n\r\n', 1)[1]
        return ws

    _pending = b''
    _message = b''
    _started = False

    def _parse(self) -> tuple[int, int, bytes] | None:
        """One whole frame from the buffer (fin, opcode, payload), or None when more bytes are needed."""
        p = self._pending
        if len(p) < 2:
            return None
        b1, b2 = p[0], p[1]
        n, i = b2 & 0x7F, 2
        if n == 126:
            if len(p) < 4:
                return None
            n, i = struct.unpack('!H', p[2:4])[0], 4
        elif n == 127:
            if len(p) < 10:
                return None
            n, i = struct.unpack('!Q', p[2:10])[0], 10
        if n > MAX_FRAME:
            raise OSError('stream frame too large')
        mask = b''
        if b2 & 0x80:
            if len(p) < i + 4:
                return None
            mask, i = p[i:i + 4], i + 4
        if len(p) < i + n:
            return None
        data, self._pending = p[i:i + n], p[i + n:]
        if mask:
            data = bytes(b ^ mask[k % 4] for k, b in enumerate(data))
        return b1 & 0x80, b1 & 0x0F, data

    def _send(self, opcode: int, payload: bytes) -> None:
        mask = os.urandom(4)
        n = len(payload)
        head = bytes([0x80 | opcode])
        head += bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack('!H', n) if n < 65536 else bytes([0x80 | 127]) + struct.pack('!Q', n)
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def send_binary(self, payload: bytes) -> None:
        self._send(0x2, payload)

    def recv(self) -> bytes | None:
        """The next whole data message; None after a close. Pings are answered here. A socket.timeout passes through
        and loses nothing: partial frames and fragments stay buffered for the next call."""
        while True:
            frame = self._parse()
            if frame is None:
                chunk = self.sock.recv(65536)
                if not chunk:
                    raise OSError('the stream closed')
                self._pending += chunk
                if len(self._pending) > MAX_FRAME + 16:
                    raise OSError('stream frame too large')
                continue
            fin, opcode, data = frame
            if opcode == 0x9:
                self._send(0xA, data)
                continue
            if opcode == 0xA:
                continue
            if opcode == 0x8:
                if not self.closed:
                    self.closed = True
                    try:
                        self._send(0x8, data[:2])
                    except OSError:
                        pass
                self.close()
                return None
            if opcode in (0x1, 0x2) or (opcode == 0x0 and self._started):
                self._message += data
                self._started = True
                if len(self._message) > MAX_FRAME:
                    raise OSError('stream message too large')
                if fin:
                    message, self._message, self._started = self._message, b'', False
                    return message

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            try:
                self._send(0x8, struct.pack('!H', 1000))
            except OSError:
                pass
        try:
            self.sock.close()
        except OSError:
            pass
