# Where things stand

A snapshot of the project, updated by hand. Last update: 2026-12-25. For how the parts work see
`docs/ARCHITECTURE.md`, `docs/DEWDROP.md` and `docs/CLEAR-SOURCE.md`. What changed per part: the change logs of
[Dewdrop](../chat/CHANGELOG.md), the [assistant](../assistant/CHANGELOG.md) and the [shared tools](../tools/CHANGELOG.md).

## Live

| Part | State |
|---|---|
| Model | Qwen3.6-35B-A3B (4-bit, MTP) on the PC's RTX 3080 Ti as `coder`; the PC sleeps between jobs and wakes on demand. A second model, `uncensored`, takes its place on request and leaves after 10 minutes without use (`pc/model-switch`) |
| Status page | Tailscale only: queue, run history, model lease, token stats, `/v1` gateway, quick chat |
| Agent loop | `agent-queue` + `agent-loop` in `devbox-0`, OpenCode; one task per fresh session, judged by tests |
| Dewdrop | Public at dewdrop.cedricschippers.dev, by invite link only. Profiles General, Clear Source and Uncensored (a separate right); web search, PubMed, files in and out |
| Dewdrop's privacy | Everything people write is encrypted in the database, with a key per account. Optional passkey lock: stored chats then need the person's passkey and the server's key together ([ENCRYPTION.md](../chat/ENCRYPTION.md)). Uncensored uses the web through the VPN or not at all |
| Clear Source | v3 research flow (plan → search → read one by one → second round → write → check), MeSH, study types, Dutch default sources |
| Homelab assistant | Terminal, looking tools, changes after a button, and a film helper in Scopeo ([assistant/README.md](../assistant/README.md)) |

## Built, waits for the owner

| What | Next step |
|---|---|
| Encrypted connection from the gateway to the PC, and no crash dumps, swap or prompt cache of the model on the PC | Install on the PC ([pc/tls-front](../pc/tls-front/README.md)); restarts the model server once |
| Dewdrop's browser: the model uses sites, you take over to log in ([README](../browser/README.md)) | Two pods in the homelab repo, a key in OpenBao and the VPN's network rule; then the right `browser` per person |
| The passkey lock | Each person switches it on in Settings. Not tried in Safari or on an iPhone yet |

## Known issues

- **Wikipedia refuses Dewdrop's page reader** (403, "respect our robot policy"). The right way is Wikipedia's own API with an honest
  name and a contact address; which address is the owner's choice.
- **Some sites stay closed**: sites that check for robots (Stack Overflow, NHG, GGZ), that need a real browser (Reddit) or that ask about cookies first
  (Tweakers, de Volkskrant). The browser helps with cookie questions, not with robot checks: Reddit showed one, and Marktplaats refuses for a
  while after many visits shortly after each other (2026-12-25), so the browser takes its time and stops when a site says no. Dewdrop says which of these it is and does not go around it.
- **The off-site backup keeps old versions for ever**, also of the time before encryption. They are encrypted by the backup
  itself. A rule in the bucket can delete them after some days; that is the owner's decision.
- **Clear Source is slow while an agent loop runs.** Every one of its ~10 model calls queues behind the agent's
  current request (one GPU, one request at a time).
- **The model can run at half speed** when other programs on the PC use the GPU (seen 2026-11-20: wallpaper, overlay and game
  launchers). Quit them while the model works.
- **Search quality limits answers** on loosely phrased topics (PubMed's best match can be off-topic).
- Waking the PC can take longer than Dewdrop's 120 s wait (`WAIT_LIMIT`); the first message after a long sleep may time out.

## Next

1. The items above that wait for the owner.
2. Language switch NL / EN for the whole app.
3. Faster Clear Source under load (batched reading).

## How the work is split

The local agent does the bulk coding in loops (a `PLAN.md` of small tasks, each with a test it must pass). Claude
(in Claude Code) writes the specs, the tests, the look, prompts and security-sensitive parts, reviews each run and
fixes what the tests didn't catch. Protected paths (`.agent-protected`) keep the agent from changing tests and specs.
