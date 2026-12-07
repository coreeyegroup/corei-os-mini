"""Upstox V3 market-data stream (1.20.0, Phase 5a, S-1.2): protobuf frames decoded without a protobuf package, a
standard-library WebSocket client, and the reader that streams, checks the stream against REST and falls back to
polling. Frames here are built with the field numbers of Upstox's MarketDataFeedV3.proto (SDK 2.31.0)."""
from __future__ import annotations

import base64
import hashlib
import json
import socket
import struct
import threading
import unittest
from unittest.mock import patch

from corei_os_mini.md import upstox_reader, upstox_stream as us


# ---------- a tiny protobuf encoder (test side only) ----------
def _varint(n: int) -> bytes:
    n &= (1 << 64) - 1
    out = b''
    while True:
        b = n & 0x7F
        n >>= 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


def v(num: int, value: int) -> bytes:
    return _varint(num << 3) + _varint(value)


def d(num: int, value: float) -> bytes:
    return _varint(num << 3 | 1) + struct.pack('<d', value)


def m(num: int, body: bytes) -> bytes:
    return _varint(num << 3 | 2) + _varint(len(body)) + body


def s(num: int, text: str) -> bytes:
    return m(num, text.encode())


def ltpc(ltp, ltt, ltq, cp):
    return d(1, ltp) + v(2, ltt) + v(3, ltq) + d(4, cp)


def quote(bq, bp, aq, ap):
    return v(1, bq) + d(2, bp) + v(3, aq) + d(4, ap)


def response(kind: int, feeds: dict[str, bytes], ts: int = 1765000000000, extra: bytes = b'') -> bytes:
    body = v(1, kind) + b''.join(m(2, s(1, k) + m(2, f)) for k, f in feeds.items()) + v(3, ts) + extra
    return body


EQ = 'NSE_EQ|INE002A01018'
IDX = 'NSE_INDEX|Nifty 50'


def equity_full(ltp=1420.5, ltt=1765000000123, bid=1420.4, ask=1420.6, vtt=123456):
    market = m(1, ltpc(ltp, ltt, 5, 1400.0)) + m(2, m(1, quote(300, bid, 250, ask)) + m(1, quote(10, bid - 0.1, 20, ask + 0.1))) + v(6, vtt) + d(7, 0.0)
    return m(2, m(1, market))      # Feed.fullFeed(2) → FullFeed.marketFF(1)


def index_full(ltp=24850.25, ltt=1765000000456):
    return m(2, m(2, m(1, ltpc(ltp, ltt, 0, 24700.0))))   # Feed.fullFeed → FullFeed.indexFF(2) → ltpc


class Decode(unittest.TestCase):
    def test_full_feed_equity_and_index(self):
        frame = response(1, {EQ: equity_full(), IDX: index_full()}, extra=s(99, 'a field from a newer proto is skipped'))
        out = us.decode(frame)
        self.assertEqual((out['type'], out['ts']), ('live_feed', 1765000000000))
        book = out['feeds'][EQ].pop('book')   # 1.29.0: every level, best first
        self.assertEqual((len(book), book[0]), (2, {'bid': 1420.4, 'bid_qty': 300, 'ask': 1420.6, 'ask_qty': 250}))
        self.assertEqual(out['feeds'][EQ], {'ltp': 1420.5, 'ltt': 1765000000123, 'ltq': 5, 'cp': 1400.0, 'bid': 1420.4, 'bid_qty': 300,
                                            'ask': 1420.6, 'ask_qty': 250, 'vtt': 123456, 'oi': 0.0})
        self.assertEqual(out['feeds'][IDX], {'ltp': 24850.25, 'ltt': 1765000000456, 'ltq': 0, 'cp': 24700.0})

    def test_ltpc_mode_and_market_info(self):
        out = us.decode(response(0, {EQ: m(1, ltpc(10.5, 1765000000000, 1, 10.0))}))
        self.assertEqual(out['type'], 'initial_feed')
        self.assertEqual(out['feeds'][EQ]['ltp'], 10.5)
        info = us.decode(v(1, 2) + m(4, m(1, s(1, 'NSE_EQ') + v(2, 2))) + v(3, 1765000000000))
        self.assertEqual((info['type'], info['segments']), ('market_info', {'NSE_EQ': 'NORMAL_OPEN'}))

    def test_negative_and_truncated(self):
        self.assertEqual(us.decode(v(3, -1))['ts'], -1, 'int64 two’s complement')
        with self.assertRaises(ValueError):
            us.decode(response(1, {EQ: equity_full()})[:-3])

    def test_quote_from_feed(self):
        feed = us.decode(response(1, {EQ: equity_full()}))['feeds'][EQ]
        q = us.to_quote(feed)
        book = q.pop('d')   # 1.29.0: the book for liquidity risk
        self.assertEqual((book['b'][0], book['s'][0], len(book['b'])), ([1420.4, 300, None], [1420.6, 250, None], 2))
        self.assertEqual(q, {'b': 1420.4, 'a': 1420.6, 'l': 1420.5, 'v': 123456, 'st': '2025-12-06T05:46:40.123000+00:00'})
        self.assertEqual(us.to_quote({'ltp': 0.0, 'ltt': 0}), None, 'an empty feed is no quote')
        self.assertEqual(us.to_quote({'ltp': 5.0, 'ltt': 0, 'bid': 0.0, 'ask': 0.0})['b'], None, 'zero depth is no price')

    def test_subscribe_frame_and_authorize(self):
        frame = json.loads(us.request_frame('sub', [EQ, IDX], 'full'))
        self.assertEqual((frame['method'], frame['data']), ('sub', {'mode': 'full', 'instrumentKeys': [EQ, IDX]}))
        self.assertTrue(frame['guid'])

        class C:
            def get(self, path, params=None):
                self.path = path
                return {'status': 'success', 'data': {'authorizedRedirectUri': 'wss://feed.example/ws?code=x'}}
        c = C()
        self.assertEqual(us.authorize(c), 'wss://feed.example/ws?code=x')
        self.assertEqual(c.path, '/v3/feed/market-data-feed/authorize')


# ---------- a local WebSocket server (plain ws://) ----------
class Server:
    def __init__(self, frames: list[bytes], close_after=True):
        self.sock = socket.socket()
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(2)
        self.port = self.sock.getsockname()[1]
        self.frames, self.close_after = frames, close_after
        self.received: list[tuple[int, bytes]] = []
        self.path = ''
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        conn, _ = self.sock.accept()
        head = b''
        while b'\r\n\r\n' not in head:
            head += conn.recv(4096)
        lines = head.decode().split('\r\n')
        self.path = lines[0].split()[1]
        key = next(line.split(': ', 1)[1] for line in lines if line.lower().startswith('sec-websocket-key'))
        accept = base64.b64encode(hashlib.sha1((key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()).decode()
        conn.sendall(f'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n'.encode())
        conn.settimeout(3)
        try:
            self.received.append(self.read(conn))            # the subscription
            conn.sendall(self.frame(0x9, b'hi'))              # ping → the client answers pong
            self.received.append(self.read(conn))
            for f in self.frames:
                half = len(f) // 2 or 1                       # the first one fragmented: binary + continuation
                if f is self.frames[0] and len(f) > 2:
                    conn.sendall(self.frame(0x2, f[:half], fin=False) + self.frame(0x0, f[half:]))
                else:
                    conn.sendall(self.frame(0x2, f))
            if self.close_after:
                conn.sendall(self.frame(0x8, struct.pack('!H', 1000)))
                self.received.append(self.read(conn))
        except (OSError, socket.timeout):
            pass
        finally:
            conn.close()

    @staticmethod
    def frame(op, payload, fin=True):
        n = len(payload)
        head = bytes([(0x80 if fin else 0) | op])
        head += bytes([n]) if n < 126 else bytes([126]) + struct.pack('!H', n) if n < 65536 else bytes([127]) + struct.pack('!Q', n)
        return head + payload

    @staticmethod
    def read(conn):
        def exact(k):
            buf = b''
            while len(buf) < k:
                chunk = conn.recv(k - len(buf))
                if not chunk:
                    raise OSError('closed')
                buf += chunk
            return buf
        b1, b2 = exact(2)
        assert b2 & 0x80, 'client frames are masked'
        n = b2 & 0x7F
        n = struct.unpack('!H', exact(2))[0] if n == 126 else struct.unpack('!Q', exact(8))[0] if n == 127 else n
        mask = exact(4)
        data = bytes(c ^ mask[i % 4] for i, c in enumerate(exact(n)))
        return b1 & 0x0F, data


class WebSocketClient(unittest.TestCase):
    def test_handshake_masking_ping_fragments_and_close(self):
        big = response(1, {EQ: equity_full(), **{f'NSE_EQ|K{i}': equity_full() for i in range(300)}})   # > 64 KiB length form
        server = Server([response(1, {EQ: equity_full()}), big])
        ws = us.WebSocket.connect(f'ws://127.0.0.1:{server.port}/feed?code=abc', timeout=3)
        ws.send_binary(us.request_frame('sub', [EQ], 'full'))
        first = ws.recv()
        self.assertEqual(us.decode(first)['feeds'][EQ]['ltp'], 1420.5, 'fragments are joined')
        self.assertEqual(len(us.decode(ws.recv())['feeds']), 301)
        self.assertIsNone(ws.recv(), 'a close frame ends the stream')
        server.thread.join(3)
        self.assertEqual(server.path, '/feed?code=abc')
        self.assertEqual(server.received[0][0], 0x2, 'the subscription is a binary frame')
        self.assertEqual(json.loads(server.received[0][1])['data']['instrumentKeys'], [EQ])
        self.assertEqual(server.received[1], (0xA, b'hi'), 'ping answered with pong')
        self.assertEqual(server.received[2][0], 0x8, 'close answered')

    def test_a_timeout_mid_frame_loses_nothing(self):
        frame = Server.frame(0x2, response(1, {EQ: equity_full()}))

        class Slow:
            def __init__(self):
                self.parts = [frame[:3], None, frame[3:20], None, frame[20:]]

            def recv(self, n):
                part = self.parts.pop(0)
                if part is None:
                    raise socket.timeout()
                return part

            def sendall(self, b):
                pass

            def close(self):
                pass
        ws = us.WebSocket(Slow())
        for _ in range(2):
            with self.assertRaises(socket.timeout):
                ws.recv()
        self.assertEqual(us.decode(ws.recv())['feeds'][EQ]['ltp'], 1420.5)

    def test_refused_handshake(self):
        sock = socket.socket()
        sock.bind(('127.0.0.1', 0))
        sock.listen(1)
        port = sock.getsockname()[1]

        def answer():
            c, _ = sock.accept()
            c.recv(4096)
            c.sendall(b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n')
            c.close()
        threading.Thread(target=answer, daemon=True).start()
        with self.assertRaises(OSError) as caught:
            us.WebSocket.connect(f'ws://127.0.0.1:{port}/x', timeout=3)
        self.assertIn('403', str(caught.exception))


# ---------- the reader: stream first, checked against REST, polling as the fallback ----------
class ReaderStream(unittest.TestCase):
    def run_reader(self, server_frames, rest_ltp, stream='AUTO', close_after=True):
        server = Server(server_frames, close_after=close_after)
        out: list[dict] = []
        rest = {'data': {'NSE_EQ:RELIANCE': {'instrument_token': EQ, 'last_price': rest_ltp, 'volume': 1,
                                              'depth': {'buy': [{'price': rest_ltp - 0.1}], 'sell': [{'price': rest_ltp + 0.1}]}}}}

        def get(client, path, params=None):
            if path == '/v3/feed/market-data-feed/authorize':
                return {'data': {'authorizedRedirectUri': f'ws://127.0.0.1:{server.port}/feed'}}
            return rest
        reader = upstox_reader.Reader({'token': 't', 'symbols': [EQ], 'heartbeat_seconds': 60, 'poll_ms': 500, 'stream': stream,
                                       'stream_attempts': 1})
        with patch.object(upstox_reader.Client, 'get', get), patch.object(upstox_reader, 'emit', out.append), \
                patch.object(upstox_reader.sys, 'stdin', iter(threading.Event().wait, True)):   # stdin open, no commands
            timer = threading.Timer(2.5, reader.stop.set)
            timer.start()
            code = reader.run()
            timer.cancel()
        server.thread.join(3)
        return code, out

    def test_stream_quotes_with_trade_time_and_the_feed_named(self):
        code, out = self.run_reader([response(1, {EQ: equity_full()}), response(1, {EQ: equity_full(ltp=1421.0, ltt=1765000001000)})],
                                    rest_ltp=1420.5, close_after=False)
        connected = next(x for x in out if x['t'] == 'connected')
        self.assertEqual(connected['feed'], 'UPSTOX_V3_STREAM')
        quotes = [x for x in out if x['t'] == 'q']
        self.assertEqual([q['l'] for q in quotes[:2]], [1420.5, 1421.0])
        self.assertIsNone(quotes[0]['st'], 'first sight: the trade time may be old')
        self.assertEqual(quotes[1]['st'], '2025-12-06T05:46:41+00:00')
        self.assertEqual(code, 0)

    def test_a_stream_that_disagrees_with_rest_is_dropped_for_polling(self):
        code, out = self.run_reader([response(1, {EQ: equity_full(ltp=1500.0)})], rest_ltp=1420.5)
        errors = [x['msg'] for x in out if x['t'] == 'error']
        self.assertTrue(any('disagrees' in e for e in errors), errors)
        self.assertTrue(any(x['t'] == 'feed' and x['feed'] == 'UPSTOX_REST_POLL' for x in out), 'the switch is announced')
        self.assertNotIn(1500.0, [x['l'] for x in out if x['t'] == 'q'], 'no unchecked stream price is published')
        self.assertIn(1420.5, [x['l'] for x in out if x['t'] == 'q'], 'polling carries on')

    def test_no_stream_at_start_polls_at_once(self):
        """Upstox refusing the stream URL (no V3 entitlement, an outage) must not leave the desk without prices."""
        out: list[dict] = []
        rest = {'data': {'k': {'instrument_token': EQ, 'last_price': 1420.5, 'volume': 1, 'depth': {}}}}

        def get(client, path, params=None):
            if path == us.AUTHORIZE:
                raise OSError('Upstox HTTP 404')
            return rest
        reader = upstox_reader.Reader({'token': 't', 'symbols': [EQ], 'heartbeat_seconds': 60, 'poll_ms': 500})
        with patch.object(upstox_reader.Client, 'get', get), patch.object(upstox_reader, 'emit', out.append), \
                patch.object(upstox_reader.sys, 'stdin', iter(threading.Event().wait, True)):
            timer = threading.Timer(1.0, reader.stop.set)
            timer.start()
            reader.run()
        self.assertEqual([x['feed'] for x in out if x['t'] == 'feed'], ['UPSTOX_REST_POLL'])
        self.assertIn(1420.5, [x['l'] for x in out if x['t'] == 'q'], 'prices within the first second')

    def test_rest_only_when_chosen(self):
        code, out = self.run_reader([], rest_ltp=1420.5, stream='REST')
        self.assertEqual(next(x for x in out if x['t'] == 'connected')['feed'], 'UPSTOX_REST_POLL')
        self.assertIn(1420.5, [x['l'] for x in out if x['t'] == 'q'])


if __name__ == '__main__':
    unittest.main()
