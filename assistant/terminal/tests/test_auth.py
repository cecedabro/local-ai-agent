from conftest import ME


def test_nothing_without_tailscale_login(site):
    import httpx

    for path in ("/", "/api/me", "/static/app.js", "/api/screen"):
        assert httpx.get(site.origin + path).status_code == 403
    assert httpx.get(site.origin + "/healthz").text == "ok"


def test_doubled_login_header_is_refused(site):
    import httpx

    r = httpx.get(site.origin + "/", headers=[("Tailscale-User-Login", "a"), ("Tailscale-User-Login", "b")])
    assert r.status_code == 403


def test_other_host_is_refused(site):
    assert site.client(Host="evil.example").get("/").status_code == 403


def test_other_origin_cannot_post(site):
    for origin in ("https://evil.example", "null", ""):
        assert site.client(Origin=origin).post("/api/login/options").status_code == 403


def test_security_headers(site):
    r = site.client().get("/")
    csp = r.headers["content-security-policy"]
    assert "script-src 'self';" in csp and "frame-ancestors 'none'" in csp and "default-src 'none'" in csp
    assert r.headers["cache-control"] == "no-store"
    assert "<script>" not in r.text and "http://" not in r.text and "https://" not in r.text


def test_passkey_needs_a_code(site):
    c = site.client()
    assert site.register(c, "guess").status_code == 403
    assert site.store.passkeys() == []


def test_code_works_once_and_expires(site):
    c = site.client()
    code = site.store.new_code()
    assert site.register(c, code).status_code == 200
    assert site.register(c, code).status_code == 403
    late = site.store.new_code()
    site.clock.offset = 601
    assert site.register(c, late).status_code == 403


def test_a_new_code_cancels_the_old_one(site):
    old = site.store.new_code()
    site.store.new_code()
    assert not site.store.code_valid(old)


def test_sign_in_and_out(site):
    c = site.signed_in()
    assert c.get("/api/me").json() == {"signed_in": True}
    assert c.get("/api/screen").text == "last lines"
    cookie = c.cookies["terminal"]
    assert c.post("/api/logout").status_code == 200
    old = site.client(Cookie=f"terminal={cookie}")
    assert old.get("/api/me").json() == {"signed_in": False}
    assert old.get("/api/screen").status_code == 401


def test_cookie_flags(site):
    c = site.client()
    site.register(c)
    flags = site.login(c).headers["set-cookie"].lower()
    assert "httponly" in flags and "samesite=strict" in flags


def test_broken_signature_and_wrong_origin(site):
    c = site.client()
    site.register(c)
    assert site.login(c, tamper=True).status_code == 401
    assert site.login(c, origin="https://evil.example").status_code == 401


def test_answer_cannot_be_replayed(site):
    c = site.client()
    site.register(c)
    answer = site.key.get(c.post("/api/login/options").text)
    assert c.post("/api/login/verify", json={"credential": answer}).status_code == 200
    assert c.post("/api/login/verify", json={"credential": answer}).status_code == 401


def test_passkey_and_session_belong_to_one_tailscale_login(site):
    c = site.signed_in()
    other = site.client(**{"Tailscale-User-Login": "guest@example.com"})
    assert site.login(other).status_code == 401
    other.cookies.set("terminal", c.cookies["terminal"])
    assert other.get("/api/screen").status_code == 401
    assert ME["Tailscale-User-Login"] == site.store.passkeys()[0][2]


def test_garbage_is_refused_not_a_crash(site):
    c = site.client()
    for body in ({}, {"credential": None}, {"credential": {"response": {"clientDataJSON": "AA"}}}):
        assert c.post("/api/login/verify", json=body).status_code == 401


def test_idle_and_longest_session(site):
    c = site.signed_in()
    site.clock.offset = site.settings.idle_seconds + 1
    assert c.get("/api/screen").status_code == 401
    site.clock.offset = 0
    c = site.client()
    site.login(c)
    for step in range(1, 30):
        site.clock.offset = step * 1700
        site.store.touch(c.cookies["terminal"])
    assert c.get("/api/screen").status_code == 401


def test_removing_a_passkey_ends_its_sessions(site):
    c = site.signed_in()
    assert site.store.remove_passkey(site.store.passkeys()[0][0])
    assert c.get("/api/screen").status_code == 401


def test_secrets_are_not_stored_readable(site):
    c = site.signed_in()
    code = site.store.new_code()
    dump = "\n".join(site.store.db.iterdump())
    assert code not in dump and c.cookies["terminal"] not in dump
