"""The hops inside the homelab (coder/inside.py; chat/ENCRYPTION.md "Inside the homelab"), with real certificates and the program that runs in front of every
service there (pc/tls-front/front.py): only our own authority counts, and nothing falls back to plain. Human-owned."""
from __future__ import annotations

import asyncio
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "pc" / "tls-front"))

import front  # noqa: E402

from coder import browse, context, gateway, inside, webroute  # noqa: E402
from coder.app import create_app  # noqa: E402
from fake_browser import KEY, FakeBrowser  # noqa: E402
from fake_images import Engine  # noqa: E402
from studio import engine as studio  # noqa: E402

EC = ["-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes"]


def run(*a: str) -> None:
    subprocess.run(["openssl", *a], check=True, capture_output=True)


def authority(d: Path, name: str) -> str:
    run("req", "-x509", *EC, "-days", "2", "-subj", f"/CN={name}", "-addext", "basicConstraints=critical,CA:TRUE", "-keyout", f"{d}/{name}.key", "-out", f"{d}/{name}.pem")
    return f"{d}/{name}.pem"


def leaf(d: Path, ca: str, name: str, san: str) -> tuple[str, str]:
    (d / f"{name}.ext").write_text(f"subjectAltName={san}\n")
    run("req", "-new", *EC, "-subj", f"/CN={name}", "-keyout", f"{d}/{name}.key", "-out", f"{d}/{name}.csr")
    run("x509", "-req", "-in", f"{d}/{name}.csr", "-CA", f"{d}/{ca}.pem", "-CAkey", f"{d}/{ca}.key", "-CAcreateserial", "-days", "2", "-extfile", f"{d}/{name}.ext", "-out", f"{d}/{name}.pem")
    return f"{d}/{name}.pem", f"{d}/{name}.key"


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    d = tmp_path_factory.mktemp("certs")
    ours = authority(d, "ours")
    authority(d, "theirs")
    good, other, wrong = leaf(d, "ours", "good", "DNS:localhost"), leaf(d, "theirs", "other", "DNS:localhost"), leaf(d, "ours", "wrong", "DNS:elsewhere")
    gw, br, fronts = Engine(), FakeBrowser(), []
    gw.start()

    def door(url: str, cert) -> str:
        f = front.Front(("127.0.0.1", 0), ("127.0.0.1", int(url.rsplit(":", 1)[1])), *cert, "local")
        threading.Thread(target=f.serve, daemon=True).start()
        fronts.append(f)
        return f"https://localhost:{f.port}"
    yield SimpleNamespace(ca=ours, gw=gw, good=door(gw.url, good), other=door(gw.url, other), wrong=door(gw.url, wrong), browser=door(br.url, good), browser_other=door(br.url, other))
    for f in fronts:
        f.close()
    gw.stop()
    br.close()


def settings(w, at: str, browser: str = ""):
    return SimpleNamespace(HOME_CA=w.ca, GATEWAY_URL=at + "/v1", STATUS_URL=at, GATEWAY_KEY="k", CTX_DEFAULT=1, SEARXNG_URL=at, VPN_SEARXNG_URL=at, VPN_PROXY_URL="http://127.0.0.1:9",
                           BROWSER_URL=browser or w.browser, BROWSER_VPN_URL="", BROWSER_KEY=KEY)


async def everything(s) -> dict[str, bool]:
    """Every kind of request Dewdrop makes inside the homelab -> did it work?"""
    out = {}

    async def tried(name, call):
        try:
            out[name] = bool(await call())
        except (gateway.GatewayError, studio.Failed, httpx.ConnectError, browse.Off):
            out[name] = False

    async def words():
        return [e async for e in gateway.stream_chat(s, [{"role": "user", "content": "hello"}], False)]

    async def pictures():
        job = {"prompt": "x", "count": 1}
        return [e async for e in studio.draw(s.GATEWAY_URL, "k", job, verify=inside.verify(s)) if "png" in e]

    async def search(profile):
        route = webroute.for_profile(profile, s)
        async with route.client as c:
            return (await c.get(route.searxng + "/search", params={"q": "x", "format": "json"})).status_code == 200

    async def opened():
        return (await browse.Client(s).call("GET", "someone", "home")).status_code in (200, 404)
    context._cache.clear()
    await tried("answer", words)
    await tried("pictures", pictures)
    await tried("search", lambda: search("general"))
    await tried("vpn search", lambda: search("uncensored"))
    await tried("browser", opened)
    return out


def test_all_of_it_works_over_tls(world):
    got = asyncio.run(everything(settings(world, world.good)))
    assert got == dict.fromkeys(got, True) and len(got) == 5


@pytest.mark.parametrize("which", ["other", "wrong"])
def test_another_authority_or_another_name_gets_nothing(world, which):
    before = len(world.gw.chat_requests())
    got = asyncio.run(everything(settings(world, getattr(world, which), world.browser_other)))
    assert got == dict.fromkeys(got, False) and len(world.gw.chat_requests()) == before


def test_outside_certificates_do_not_count_inside(world):
    """The context for inside knows one authority, not the hundred of the web."""
    ctx = inside.verify(settings(world, world.good))
    assert len(ctx.get_ca_certs()) == 1 and ctx.check_hostname


def test_the_open_web_is_checked_as_always(world):
    """Only the search engine's own address uses our authority; a page with a certificate of ours is as strange as any other."""
    async def go():
        async with inside.web(settings(world, world.good)) as c:
            with pytest.raises(httpx.ConnectError):
                await c.get(world.browser + "/healthz")
    asyncio.run(go())


def test_a_plain_address_does_not_start(world, tmp_path):
    base = {"DATA_DIR": str(tmp_path), "ADMIN_USER": "cedric", "ADMIN_PASSWORD": "admin-password-123", "HOME_CA": world.ca,
            "GATEWAY_URL": world.good + "/v1", "STATUS_URL": world.good}
    assert create_app(base)
    for name in ("GATEWAY_URL", "SEARXNG_URL", "VPN_SEARXNG_URL", "BROWSER_URL"):
        with pytest.raises(ValueError, match=name):
            create_app({**base, name: "http://127.0.0.1:1"})
    with pytest.raises(OSError):
        create_app({**base, "HOME_CA": str(tmp_path / "none.pem")})
