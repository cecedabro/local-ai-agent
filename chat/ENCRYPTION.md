# Encrypted chats: the design

Status: **account keys are on since 2026-12-25** (all accounts). **The passkey lock is built**; every person switches it on for
their own account under Settings. The parts of "the end goal" that it does not do yet are listed there.
Decided by Cédric on 2026-12-25: everything that can be encrypted is, existing chats too; every account gets its own key by
itself, new accounts when they are made; the account's passkey takes that key over later (no passphrase).

## Now: account keys, held by the server

- Every account has its own random 32-byte key (table `account_keys`), stored wrapped with `VAULT_KEY`. That one lives in
  the pod's secret, outside the database and its backups.
- Each chat and file has its own key, derived from the account key (HKDF). Values are stored as `dv1:...` (AES-256-GCM),
  bound to user, table, column and row. All of it is in `coder/vault.py` and `coder/db.py`; the rest of the app sees plain rows.
- **What this gives:** the database, the volume and new backups are unreadable without `VAULT_KEY`.
- **What it does not give:** the server can still open everything, so can whoever has full access to the cluster. Only the
  passkey step below changes that. Do not call it end-to-end in the app.
- `VAULT_KEY` lost = every chat lost. A wrong or missing key: Dewdrop refuses to start and changes nothing.

Switching on (needs Cédric's yes: a new secret, and it changes every stored chat):
1. Wait for or make a Longhorn backup. Make `VAULT_KEY` (`openssl rand -base64 32`), keep a copy in OpenBao **and** outside the
   homelab, add it to the secret and the deployment. After the restart new text is encrypted.
2. In the pod: `python -m coder.cli vault-status` (counts only), `vault-encrypt --yes`, `vault-status` again: 0 readable.
   One transaction; each value is opened again and compared before it replaces the old one.
3. Undo: `vault-decrypt --yes`, then remove `VAULT_KEY` and restart. An older Dewdrop version can't read an encrypted database.

## Pictures (chat/SPEC.md §22)

Each picture has its own random key, which encrypts its two files (`imagegen/studio/store.py`). That key, the text and the settings are rows in
`images.db`, next to the pictures: on the volume **without backups**. So a deleted picture leaves no text behind in a new backup. New pictures need the passkey lock to be on.

- **The rows have their own key** (table `image_keys` in `coder.db`, encrypted with the account key). Switching the lock on or off encrypts only that key again, never `images.db`: SQLite can't
  change two files in one all-or-nothing step, and a power cut in between would lose every picture.
- Switching the lock on also makes a new key for the pictures after it, because a backup from before can hold the old one.
- In the backups: the row keys, encrypted. Not in them: texts, settings, file names, how many pictures.
- **Rows from before 2026-12-26** were in `coder.db`. They move when their owner opens Images, because the server alone can't read them. Backups from before that keep them, encrypted with both keys:
  the daily ones for 7 days, the off-site ones until somebody deletes them there.
- A picture you send **in a chat** is a file of that chat (table `files`): encrypted with the account key like your messages, and in the backups with them. Delete the chat and it is gone.
- A picture the model makes in a chat is one of these pictures; the chat keeps only its number, encrypted. What the image model was asked is not in the backups. What you asked
  the chat is, like every message, encrypted.
- `coder.db` put back from an old backup: pictures whose row key is not in it can't be opened any more, and are left out of the list. An older Dewdrop version doesn't see `images.db`.

## On the way: from the screen to the model and back

HTTPS ends at Cloudflare, which opens it and sends it on. So everything is encrypted once more by us:

```
browser ══ sealed channel, inside HTTPS, through Cloudflare ══► Dewdrop ══ TLS ══► gateway ══ TLS ══► PC (tls-front) ──► model, same machine
                                                                   ╠══ TLS ══► search engines (searxng-home, searxng)
                                                                   ╚══ TLS ══► browsers (browser-home, browser-vpn)
```

**Browser to Dewdrop** (`coder/channel.py`, `static/js/tunnel.js`, SPEC §24). Every page makes a new pair of keys with the server (P-256, HKDF), one AES-256-GCM key per
direction, in memory only. From then on `fetch()` sends every `/api` call through it: messages, answers while they are being written, titles, files, pictures, passwords.
Cloudflare sees `POST /api/sealed` and noise. The server refuses `/api` outside the channel, so something that is forgotten stops working instead of leaking.
A request can't be sent twice, and an answer that is cut off or changed on the way gives an error.

| Cloudflare can still see | because |
|---|---|
| that somebody uses Dewdrop, from which address, when, and about how much is sent | it passes the traffic on. Lengths are rounded up to 256 bytes, so not the length of each word |
| the pages themselves: layout, scripts, and your **username** | a page has to load before its script can make a channel. No chat, title or picture is in them |
| the cookies | the browser sends them itself. With the session cookie it could act as you. With the passkey lock on, stored text opens only while you have it unlocked |
| the one-time code of an invite or device link | that browser has no page yet. It works once |

**This stops looking, not breaking in.** Cloudflare could change the page's scripts on the way and read along from then on; so could anybody who takes over the Cloudflare account.
No web page can protect itself against the one who delivers it. Only an app, or a way in without Cloudflare (Tailscale), would.

**Inside the homelab** (`coder/inside.py`). The network between the nodes is not encrypted, so Dewdrop uses TLS 1.3 to all it talks to, and accepts only certificates of the homelab's
own authority (`HOME_CA`). A small program next to each service does the TLS (`pc/tls-front/front.py`, the same as on the PC). With `HOME_CA` set, a plain address inside
means Dewdrop does not start; another certificate means no answer. It never goes on in plain.

Still plain, on purpose or for now:
- **cloudflared to Dewdrop**: the channel is inside it, so only what Cloudflare can see too. The encrypted door is there; the route in the Cloudflare dashboard has to be changed by hand.
- **Dewdrop to the VPN gateway**: that proxy has no TLS. Websites are https themselves, so only their names can be read there, and pages that are plain http anyway.
- **Out of the house**: search words go to search engines, and pages come from websites. That is what searching is.

## The passkey lock: two keys for one account

Cédric's wish (2026-12-25): stored chats open only with the person's passkey **and** the server's master key together.

- Switching it on gives the account a new key, made from two parts: a **server part** (random, stored wrapped with `VAULT_KEY`)
  and a **device part** (32 random bytes made in the browser). Everything of the account is encrypted again with it, in one
  transaction, each value opened and compared. The old key, which older backups still hold, opens nothing any more in new data.
- The server stores the device part only in **boxes** (table `locks`): one per passkey, encrypted with what that passkey makes
  (WebAuthn PRF), and one for the **recovery code** (160 random bits, shown once, typed back before anything changes).
- **Unlocking:** the browser opens a box and hands the device part over, encrypted to a key pair the server makes at every start,
  so it does not pass Cloudflare readable. The server makes the account key and keeps it **in memory only**, for that signed-in
  session, until sign-out, a restart or 15 minutes without use. A running answer keeps it until it is done.
- One Face ID signs in and unlocks. After a password sign-in the chats stay locked: every read gives 423, the pages go to `/unlock`.
- An older key (from before a switch) is noticed by the account's `proof` and never used to write.
- Code: `coder/lock.py`, `coder/vault.py`, `coder/db.py` (`lock_*`, `_change_key`), `static/js/lock.js`. Tests: `test_lock.py`,
  `tests/js/lock.test.mjs`, the browser test "passkey lock".

| Someone who has... | can read the stored chats of a locked account? |
|---|---|
| the database, a new backup, and `VAULT_KEY` (an admin) | no |
| the person's passkey or recovery code, but not the server | no |
| the person's password | no |
| a backup from before the lock was switched on, and `VAULT_KEY` | yes, until that backup expires |
| control of the running Dewdrop pod while the person has it unlocked | **yes, all chats of that account**, not only the open one |
| the power to change Dewdrop's code | yes, from the next time the person unlocks |

Passkey and recovery code both lost, or `VAULT_KEY` lost = that account's chats are gone. Nobody can bring them back.
An admin can still delete an account, not read it. `vault-decrypt` refuses while an account is locked.

# The end goal: the server gets the key of one chat at a time

What the lock above does not do yet: hand over only the key of the open chat. Sending the text encrypted past Cloudflare is done ("On the way").
Where this part and the section above differ, the section above is how it works today.

## What it protects against, and what it does not

| Someone who has... | can read the chats? |
|---|---|
| the database, the volume, a new backup, the logs | no |
| the traffic at Cloudflare | no, as long as Cloudflare only looks and does not change the page's code |
| an admin account in Dewdrop, or the person's password only | no |
| control of the Dewdrop pod or the PC while an answer is being made | yes, that chat, while it lasts |
| the power to change Dewdrop's code | yes, from the next time the person unlocks |
| the person's unlocked device, or their synced passkeys | yes |

The model must read a message to answer it, so this is not end-to-end like a messenger. Say so in the app.

Still readable by design: usernames, dates, the profile, the number and size of messages and files, token counts.
The browser (SPEC §21): allowed sites and logins are encrypted like chats, and what you type while you have the browser is encrypted up to the server, and so are
the pictures of the page. While a browser is open its logins are in the memory of its pod.
Web searches go to outside search engines as plain words; that is the profile's web switch, not this design.

## Keys

- **Main key**: 32 random bytes, made on the device. The server only ever stores wrapped copies.
- **Per passkey**: WebAuthn PRF output -> HKDF-SHA-256 -> a key that wraps the main key (AES-256-GCM). Every extra
  passkey adds a wrapped copy, made on an unlocked device.
- **Recovery code**: 160 random bits, shown once; wraps the main key the same way. Encryption can't be switched on, and
  the last passkey can't be removed, before the person has typed the code back once.
- **Chat key**: one per chat, derived from the main key (as now), so the device can send only that one. Title, messages, thinking, trail, sources and
  the checker's report are encrypted with it.
- **File key**: derived per file. A derived settings key: folder names, instructions, sources and their documents.
- **Taking over from the server**: the device makes a new main key and everything is encrypted again with it, because the
  old one may still be in backups together with its wrapped copy.
- Every ciphertext is bound (AES-GCM additional data) to its user, table, row and field, so rows can't be swapped.
  Each encryption uses a new random nonce, and a version byte leaves room for change.
- PRF output, main key and recovery code never go to the server. `toJSON()` of a passkey answer contains the PRF
  result, so the sign-in code must strip it before posting. A test checks the request body.

## One message

1. The device seals the chat key, the settings key and the file keys it needs to the server's public key (P-256 ECDH, HKDF, AES-GCM),
   and sends the message encrypted with the chat key.
2. The server opens them in memory, builds the prompt, asks the model and encrypts every event of the answer with the
   chat key: also the live stream goes through Cloudflare as ciphertext.
3. It stores only ciphertext. It forgets the keys when the answer is done and the reconnect time is over, so a locked
   phone still gets its answer. Keys never go to disk, logs, error texts or the gateway.
4. Summarising and exporting work the same way: the keys come with the request. The device decrypts what it shows and searches.

## Unlocking and locking

One Face ID signs in and unlocks. The main key lives on the device as a key the page can use but not read out, and is
wiped at sign-out and after 15 minutes without use. A password sign-in opens the account but the chats stay locked.

## Existing chats and old copies

- Encrypting happens per account while it is unlocked, in one transaction, and is checked by decrypting every row on
  the device before the plain text goes. Then `secure_delete`, `VACUUM` and a WAL checkpoint, so the old text is not left in the file.
- A fresh backup first. Deleting the plain text needs Cédric's yes at that moment.
- The readable backups on the NAS were deleted on 2026-12-25. The off-site bucket has no rule that removes old versions, so the readable
  ones from before that day stay there, encrypted by the backup itself. A rule that deletes old versions needs the owner's yes.

## Traces outside the database

Cédric's rule (2026-12-26): nothing of Dewdrop may be readable anywhere without **both** the master key and the person's passkey. Checked that day with a made-up word, sent to the
chat model, and with the words of test images; both searched for in every log:

| Place | What is there |
|---|---|
| logs of Dewdrop, the gateway and the browser (Loki, 14 days) | no texts: addresses, times and counts. An answer that fails logs only the kind of error |
| logs on the PC | no texts: token counts and speeds |
| the gateway's database | times, token counts and errors per request, no texts |
| SearXNG's logs | search words until 2026-12-25; gone from Loki by 2027-01-08. Cut off since |
| crash dumps | off in Dewdrop, the gateway, the TLS helper and both model servers |
| swap | off for the pods (Kubernetes) and on the PC for the model servers and the TLS helper |
| temporary files (an upload over 1 MB) | `/tmp` of Dewdrop, the gateway and SearXNG is memory, not a disk (homelab repo) |

**Still there:**
- **Backups from before the lock** (2026-12-25): the master key alone opens those. Off-site they stay until somebody deletes the old versions.
- **An account whose owner has not switched the lock on:** the master key alone opens it. Only the owner can switch it on. Images need the lock already.
- **The PC's memory:** the chat model keeps the last texts there until it stops, for speed. Windows can put that memory in its page file (`D:\pagefile.sys`).
- **Readable by design:** usernames, dates, profile, sizes and counts.

## The rest of the path

- Done 2026-12-26: gateway to PC is TLS (`pc/tls-front`, status/SPEC.md §18); the other hops: "On the way".
- llama-server keeps the last prompts in memory for speed. Swapping the model restarts it, so Uncensored's are gone after 10 minutes without use.
  Prepared, installed together with the above: no crash dumps, no swap (WSL's; not Windows' own page file), and no cache of earlier chats for Uncensored.
- Done 2026-12-25: SearXNG logged the search words when a search engine refused. Its log lines are now cut at the "?". Older lines leave Loki after
  14 days.
- Done: a web page can't make the model send a chat away in an address (SPEC §12.3).

## Steps, each its own pull request

1. Done: the passkey check (Cédric's iPhone and MacBook give the same codes, 2026-12-25: one passkey opens both). Replaced by the lock.
2. Done: account keys held by the server, encrypting what exists, undo.
3. Done: the passkey lock with a recovery code.
4. The browser's side of the same format, with test vectors both sides must agree on.
5. Done: the search log, the link to the PC, the model's memory, and everything on the way ("On the way").
