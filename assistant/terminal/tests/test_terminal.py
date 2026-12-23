import json
import time

import pytest
from conftest import ME
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect


def open_ws(site, cookie="", origin=None, headers=None):
    extra = dict(ME if headers is None else headers)
    if cookie:
        extra["Cookie"] = f"terminal={cookie}"
    return connect(site.origin.replace("http", "ws") + "/ws", origin=origin or site.origin, additional_headers=extra,
                   legacy=True)


def read_until(ws, text, seconds=10):
    got, end = b"", time.time() + seconds
    while text not in got:
        got += ws.recv(timeout=max(0.1, end - time.time()))
    return got


def close_code(ws, seconds=20):
    with pytest.raises(ConnectionClosed) as e:
        while True:
            ws.recv(timeout=seconds)
    return e.value.rcvd.code


def test_type_and_read(site):
    c = site.signed_in()
    with open_ws(site, c.cookies["terminal"]) as ws:
        ws.send(b"echo $((40+2))x\n")
        read_until(ws, b"42x")


def test_resize_reaches_the_program(site):
    c = site.signed_in()
    with open_ws(site, c.cookies["terminal"]) as ws:
        ws.send(json.dumps({"cols": 51, "rows": 17}))
        ws.send(b"stty size\n")
        read_until(ws, b"17 51")


def test_large_paste_and_large_output(site):
    c = site.signed_in()
    with open_ws(site, c.cookies["terminal"]) as ws:
        ws.send(b"stty -echo; cat > /dev/null; echo pasted$((1+1))\n")
        time.sleep(0.5)
        for _ in range(4):
            ws.send(b"x" * 79 + b"\n" + (b"y" * 79 + b"\n") * 600)
        ws.send(b"\x04")
        read_until(ws, b"pasted2")
        ws.send(b"i=0; while [ $i -lt 20000 ]; do echo line$i; i=$((i+1)); done; echo done$((3+4))\n")
        read_until(ws, b"done7", 30)


def test_another_website_cannot_connect_even_with_the_cookie(site):
    cookie = site.signed_in().cookies["terminal"]
    for kw in ({"origin": "https://evil.example"}, {"origin": "null"}, {"headers": {}}):
        with pytest.raises(Exception, match="403"):
            open_ws(site, cookie, **kw)


def test_no_session_no_shell(site):
    assert close_code(open_ws(site)) == 4401
    assert close_code(open_ws(site, "guess")) == 4401


def test_terminal_closes_when_idle(site):
    c = site.signed_in()
    ws = open_ws(site, c.cookies["terminal"])
    ws.send(b"echo $((40+2))x\n")
    read_until(ws, b"42x")
    site.clock.offset = site.settings.idle_seconds + 5
    ws.send(b"echo should-not-run > /dev/null\n")
    assert close_code(ws) == 4401


def test_bad_messages_end_the_connection_not_the_server(site):
    c = site.signed_in()
    for bad in ("not json", "[]", '{"cols": "x", "rows": 1}', '{"cols": 1}'):
        assert close_code(open_ws_and_send(site, c, bad)) == 1011
    assert c.get("/api/me").json()["signed_in"]


def open_ws_and_send(site, c, text):
    ws = open_ws(site, c.cookies["terminal"])
    ws.send(text)
    return ws


def test_at_most_five_terminals(site):
    c = site.signed_in()
    socks = [open_ws(site, c.cookies["terminal"]) for _ in range(5)]
    time.sleep(0.3)
    assert close_code(open_ws(site, c.cookies["terminal"])) == 4429
    for s in socks:
        s.close()


def test_the_end_of_the_shell_closes_the_page(site):
    c = site.signed_in()
    ws = open_ws(site, c.cookies["terminal"])
    ws.send(b"exit\n")
    assert close_code(ws) == 4000
