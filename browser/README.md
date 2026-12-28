# Dewdrop's browser

A real Chromium in the homelab that Dewdrop's model can use and you can watch, with a "Take over" button to log in yourself.
Dewdrop's side is `chat/coder/browse.py`; the rules for both are in `chat/SPEC.md` §21.

```
you ── Dewdrop's page ── Dewdrop (chat/) ── this service ── Chromium ── proxy.py ── the internet
                              │                                          (home, or the VPN)
                          the model
```

| File | What |
|---|---|
| `browserd/app.py` | The HTTP side. Only Dewdrop has the key |
| `browserd/session.py` | One browser: what the model does, what you do, the live picture |
| `browserd/rules.py` | What the model may do by itself, what needs your yes, what it never may |
| `browserd/proxy.py` | The only way out for Chromium: public addresses on ports 80 and 443, or everything through the VPN |
| `browserd/page.js`, `info.js` | The page as text with a number for every button, link and field |
| `browserd/results.py` | Its own search page, made of what Dewdrop's search engine found |
| `browserd/mask.js` | Makes dots of what you typed before the model gets a picture |

## Settings

| Variable | |
|---|---|
| `BROWSER_KEY` | Shared with Dewdrop, at least 20 characters |
| `VPN_PROXY_URL` | Set: this pod only goes out through the VPN. Empty: only from home. One pod does one of the two, so run it twice |
| `MAX_BROWSERS` | Open browsers at once (3). Count on 0.5 to 1 GB of memory each |
| `CHROMIUM_SANDBOX` | `0` in the image, see below |

A browser closes after 15 minutes without use. This service stores nothing: Dewdrop keeps the logins, encrypted, and sends them along when a
browser opens. It logs no addresses and no names. The logins it hands back are only of sites where you were or that you allowed.

## Safety

- The limits are in the code and not in the prompt, because a web page can try to talk the model into something.
- Chromium's own sandbox does not start in a pod without extra rights (tried 2026-12-25), so it is off. The pod has to be the wall: no rights, a read-only
  disk, no Kubernetes token, a user namespace of its own (`hostUsers: false`), no way into the home network or the cluster. Someone who breaks out of a page gets the logins of the browsers that are
  open in that pod, and nothing else.
- It says honestly what it is and does not go around robot checks. A site that refuses it stays closed. Searching goes through our own search engine, because the others refuse it.

## Tests

`make -C browser test` uses a real Chromium and made-up sites. Without Playwright's own Chromium: `browser/.venv/bin/playwright install chromium`,
or set `CHROME_BIN`.
