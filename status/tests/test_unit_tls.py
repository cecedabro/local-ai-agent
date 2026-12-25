"""The encrypted way to the PC (SPEC §18): only the PC's own certificate is accepted, and never a plain fallback. Human-owned."""
from __future__ import annotations

import json
import ssl
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from test_contract import TOKEN, app
from test_unit_gateway import FakeLlama


def certificate(folder: str, name: str) -> tuple[str, str]:
    cert, key = f"{folder}/{name}.pem", f"{folder}/{name}.key"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "2",
                    "-subj", "/CN=pc", "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", key, "-out", cert], check=True, capture_output=True)
    return cert, key


class TlsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.good, self.other = certificate(self.dir.name, "good"), certificate(self.dir.name, "other")

    def gateway(self, shows: tuple[str, str], scheme: str = "https", ca: str | None = "") -> tuple[int, dict, FakeLlama]:
        """One question through a gateway that trusts `good`, to a model that shows this certificate."""
        llama = FakeLlama()
        self.addCleanup(llama.srv.server_close)
        self.addCleanup(llama.srv.shutdown)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(*shows)
        llama.srv.socket = ctx.wrap_socket(llama.srv.socket, server_side=True)
        srv = app.make_server("127.0.0.1", 0, db_path=f"{self.dir.name}/s.db", token=TOKEN, llama_url=f"{scheme}://127.0.0.1:{llama.srv.server_port}/v1",
                              llama_key="k", gateway_clients={"key-1": ("dewdrop", "interactive")}, llama_ca=self.good[0] if ca == "" else ca)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}/v1/chat/completions", method="POST",
                                     data=json.dumps({"tag": "a", "messages": []}).encode(),
                                     headers={"Authorization": "Bearer key-1", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.loads(r.read()), llama
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read()), llama

    def test_the_right_certificate(self) -> None:
        status, body, _ = self.gateway(self.good)
        self.assertEqual((status, body["choices"][0]["message"]["content"]), (200, "hi a"))

    def test_another_certificate_gets_nothing(self) -> None:
        status, _, llama = self.gateway(self.other)
        self.assertEqual((status, llama.order), (502, []))

    def test_never_plain_by_accident(self) -> None:
        with self.assertRaises(ValueError):
            self.gateway(self.good, scheme="http")


if __name__ == "__main__":
    unittest.main()
