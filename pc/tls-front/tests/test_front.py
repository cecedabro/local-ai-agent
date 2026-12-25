"""The TLS door: python3 -m unittest discover -s pc/tls-front/tests"""
import http.server
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import front  # noqa: E402

BIG = bytes(range(256)) * 12000          # 3 MB


class Model(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/stream":
            self.send_response(200)
            self.end_headers()
            for i in range(3):
                self.wfile.write(b"data: %d\n\n" % i)
                self.wfile.flush()
                time.sleep(0.15)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(BIG)))
        self.end_headers()
        self.wfile.write(BIG)

    def do_POST(self):
        got = self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(str(len(got)).encode() + (b" same" if got == BIG else b" different"))

    def log_message(self, *a):
        pass


class FrontTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.cert, cls.key = f"{cls.dir.name}/cert.pem", f"{cls.dir.name}/key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "2",
                        "-subj", "/CN=test", "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", cls.key, "-out", cls.cert],
                       check=True, capture_output=True)
        cls.model = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Model)
        cls.model.handle_error = lambda *a: None             # a test that hangs up early is not an error
        threading.Thread(target=cls.model.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.model.shutdown()
        cls.model.server_close()
        cls.dir.cleanup()

    def door(self, plain="all", target=None):
        f = front.Front(("127.0.0.1", 0), target or self.model.server_address, self.cert, self.key, plain)
        threading.Thread(target=f.serve, daemon=True).start()
        self.addCleanup(f.close)
        return f

    def ask(self, f, path="/", scheme="https", data=None, ctx=None):
        ctx = ctx or (ssl.create_default_context(cafile=self.cert) if scheme == "https" else None)
        return urllib.request.urlopen(f"{scheme}://127.0.0.1:{f.port}{path}", data=data, context=ctx, timeout=10)

    def test_encrypted_and_plain_on_one_port(self):
        f = self.door()
        for scheme in ("https", "http"):
            with self.ask(f, scheme=scheme) as r:
                self.assertEqual(r.read(), BIG)
            with self.ask(f, scheme=scheme, data=BIG) as r:
                self.assertEqual(r.read(), b"%d same" % len(BIG))

    def test_tokens_come_through_one_by_one(self):
        t = time.monotonic()
        with self.ask(self.door(), "/stream") as r:
            self.assertEqual(r.readline(), b"data: 0\n")
            self.assertLess(time.monotonic() - t, 0.3)
            self.assertIn(b"data: 2", r.read())

    def test_a_client_that_does_not_know_the_certificate_refuses(self):
        with self.assertRaises(urllib.error.URLError):
            self.ask(self.door(), ctx=ssl.create_default_context())

    def test_nothing_readable_on_the_wire(self):
        seen = bytearray()
        f = self.door()
        spy = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(spy.close)

        def relay():
            a, _ = spy.accept()
            b = socket.create_connection(("127.0.0.1", f.port))

            def copy(x, y):
                while data := x.recv(65536):
                    seen.extend(data)
                    y.sendall(data)
                y.close()
            threading.Thread(target=copy, args=(b, a), daemon=True).start()
            try:
                copy(a, b)
            except OSError:
                pass
        threading.Thread(target=relay, daemon=True).start()
        ctx = ssl.create_default_context(cafile=self.cert)
        with urllib.request.urlopen(f"https://127.0.0.1:{spy.getsockname()[1]}/", data=b"zeepaardje" * 50, context=ctx, timeout=10) as r:
            r.read()
        self.assertGreater(len(seen), 500)
        self.assertNotIn(b"zeepaardje", seen)

    def test_a_model_that_is_off_looks_off(self):
        with socket.create_server(("127.0.0.1", 0)) as s:
            closed = s.getsockname()
        for scheme in ("https", "http"):
            with self.assertRaises(OSError):
                self.ask(self.door(target=closed), scheme=scheme)

    def test_plain_only_from_this_pc(self):
        with self.ask(self.door("local"), scheme="http") as r:
            self.assertEqual(r.status, 200)
        f = self.door("local")
        a, b = socket.socketpair()
        a.sendall(b"GET / HTTP/1.1\r\n\r\n")
        f.slots.acquire()
        f._one(b, "172.19.0.1")
        self.assertEqual(a.recv(10), b"")
        with self.assertRaises(ValueError):
            front.Front(("127.0.0.1", 0), ("127.0.0.1", 1), self.cert, self.key, "nobody")

    def test_silent_and_strange_visitors_do_not_stop_it(self):
        f = self.door()
        silent = socket.create_connection(("127.0.0.1", f.port))
        self.addCleanup(silent.close)
        with socket.create_connection(("127.0.0.1", f.port)) as s:
            s.sendall(b"\x16nonsense" * 10)
            s.settimeout(5)
            try:
                while s.recv(100):
                    pass
            except ConnectionError:
                pass
        with self.ask(f) as r:
            self.assertEqual(r.status, 200)


if __name__ == "__main__":
    unittest.main()
