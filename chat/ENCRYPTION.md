# Encrypted chats: the design

Status: **step 1 only** (the passkey check on the settings page). Nothing is encrypted yet.
Decided by Cédric on 2026-12-25: the account's own passkey opens the chats (no passphrase),
everything that can be encrypted is, and existing chats are encrypted too.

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
Web searches go to outside search engines as plain words; that is the profile's web switch, not this design.

## Keys

- **Main key**: 32 random bytes, made on the device. The server only ever stores wrapped copies.
- **Per passkey**: WebAuthn PRF output -> HKDF-SHA-256 -> a key that wraps the main key (AES-256-GCM). Every extra
  passkey adds a wrapped copy, made on an unlocked device.
- **Recovery code**: 160 random bits, shown once; wraps the main key the same way. Encryption can't be switched on, and
  the last passkey can't be removed, before the person has typed the code back once.
- **Chat key**: one per chat, made on the device, wrapped by the main key. Title, messages, thinking, trail, sources and
  the checker's report are encrypted with it.
- **File key**: one per file or profile document. **Account key**: folder names, instructions, notes on sources.
- Every ciphertext is bound (AES-GCM additional data) to its user, table, row and field, so rows can't be swapped.
  Each encryption uses a new random nonce, and a version byte leaves room for change.
- PRF output, main key and recovery code never go to the server. `toJSON()` of a passkey answer contains the PRF
  result, so the sign-in code must strip it before posting. A test checks the request body.

## One message

1. The device seals the chat key, the account key and the file keys it needs to the server's public key (P-256 ECDH, HKDF, AES-GCM),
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
- Older backups stay readable until they expire: 7 days on the NAS; the off-site copy is encrypted, and how long it
  keeps old versions depends on the bucket's setting (to check).

## The rest of the path

- Gateway to PC is plain HTTP on the home network today: give llama-server a certificate the gateway checks. This changes
  the PC, so it needs its own yes.
- llama-server keeps the last prompts in memory for speed. Clear them when the uncensored model is unloaded, and check
  the PC's page file and crash dumps.
- SearXNG's log lines can contain search terms and go to Loki: stop logging them.

## Steps, each its own pull request

1. **Passkey check** on iPhone and MacBook: same passkey code and same key code on both, also from the home screen app.
   Different key codes: each device gets its own passkey and wrapped copy. No key at all: talk again before going on.
2. The crypto library for browser and server, with fixed test vectors both sides must agree on.
3. Keys, unlock, recovery code; new chats encrypted behind a switch, tried with a test account.
4. Files, documents, folders, instructions, export, summarising.
5. Existing chats, then the old copies.
6. The link to the PC, the model's memory, the search log.
