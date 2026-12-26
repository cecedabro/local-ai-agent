# Plan: images in Dewdrop

Agreed with Cédric on 2026-12-26. The facts behind it are in [FINDINGS.md](FINDINGS.md); what is done so far is in [README.md](README.md).

**Decided:** no sexual images of children, built in from the first version. Only Cédric can use it until there is an automatic check of
the finished images. The link to the PC is encrypted first. Images are not backed up.

## 1. What Cédric asked for

- Built into Dewdrop, switched on like Uncensored. Our own tools, no downloaded interface, as little extra software as possible.
- The same encrypted path as the chats. Stored images open only with the person's passkey **and** the master key from OpenBao.
- One fixed rule: no sexual images of children. No other content rules for now. They are easy to find and change, so that he can add his own
  before his brother gets access.
- Powerful but simple: every setting reachable, no black box.
- First use: realistic food in the style of the old Dutch masters.

## 2. How it works

```
browser ──► Cloudflare ──► Dewdrop ──► gateway ══► PC :8080 (tls-front) ──► 127.0.0.1:8081
                             │        (status)                               coder │ uncensored │ image
                             ├─ rules.py                                     one at a time
                             ├─ database: prompt, settings and image key, encrypted
                             └─ image files: encrypted
```

1. You open **Images** in Dewdrop. The PC stops `coder` and starts the image engine. The loading bar of Uncensored shows it.
2. You type a prompt and press Make. Dewdrop runs `rules.py`, then sends the job to the gateway.
3. The gateway waits its turn in the same queue as the chats, passes the job on and reports every step. Stop really stops it.
4. Dewdrop encrypts the image before it touches a disk, and shows it.
5. `coder` comes back when somebody chats, or after 10 minutes without a new image.

`ai off` and the CV stack still win. While an agent loop runs, images are refused with a clear message, like Uncensored now.

**The page is a bench, not a chat.** One box for the prompt, a row of settings (preset, size, steps, seed, how many), and your
images below. What you type goes to the model word for word: no hidden prompt, nothing rewritten.

## 3. What we use and what we write

| Part | Whose | What it does |
|---|---|---|
| stable-diffusion.cpp | open source, pinned version, built by us | turns a prompt into an image, nothing else |
| model files | downloaded, checksum checked | FLUX 3 Klein first |
| the switch, gateway, page, rules, storage, encryption | **ours** | everything around it |

No Python on the PC beyond our own small scripts, no Docker container, no new service in the cluster.

New code goes in this folder:

```
imagegen/
  studio/rules.py       the restrictions (§5)
  studio/presets.toml   every model and setting, in plain text
  studio/engine.py      turns a preset and a prompt into a job, and reads the answer
  studio/store.py       save, open and delete one encrypted file
  pc/                   build script, download script, systemd unit, settings file
  tests/
```

`studio/` ships inside Dewdrop, as `tools/webtools` does now. The rest are small changes in code that exists:

| Where | Change |
|---|---|
| `pc/model-switch` | knows three choices; `image` stops llama-server and starts the image engine. A reboot still starts `coder` |
| `pc/power/ai-ctl`, `pc/gpu-gate/cv-gpu-swap` | also stop the image engine. **Easy to forget:** without it `ai off` leaves it running |
| `status/app.py` | "uncensored" is written into 30 lines; it becomes a list of models. One new route for images, for Dewdrop only |
| `chat/coder` | the right `images`, a table `images`, the page |
| homelab repo | one volume and two settings |

A preset looks like this, so a new model or style is a few lines of text and no code:

```toml
[flux-klein]
model = "flux3-image-klein-int8-convrot.safetensors"
steps = 16
cfg = 1.0

[dutch-masters]
model = "Krea-2-Turbo-Q4_K_M.gguf"
steps = 8
cfg = 1.0
loras = [{ file = "willem-van-aelst.safetensors", strength = 0.8 }]
```

## 4. Encryption

### What exists already, and one surprise

- **The two-key lock exists.** With the passkey lock on, an account's key is made from two halves: one stored under `VAULT_KEY` (from
  OpenBao), one that only the passkey or recovery code can open. We use exactly this. No new master key.
- **The encrypted link to the PC** (`pc/tls-front`) is on since 2026-12-26, for chats and images.

### How an image is stored

- Every image gets its own random key. The image file and its thumbnail are encrypted with that key.
- That key, the prompt and the settings go in `images.db` on the same volume, encrypted with a key of the account (`chat/ENCRYPTION.md`, "Pictures").
- To open an image you need both halves, then the image key, then the file. AES-256-GCM, as in `chat/coder/vault.py`.
- **Why a key per image:** switching the lock on or off encrypts everything of an account again in one go. Now only the small keys
  change, not gigabytes of pictures.
- **Images need the lock to be on.** Without it Dewdrop asks you to switch it on in Settings. So every image has two keys from the start.

### Where the images live: S3 or a folder?

**An encrypted folder on its own volume now. S3 later, if there is a reason.**

| | Folder on a Longhorn volume | S3 server in the cluster |
|---|---|---|
| Extra software | none | one more server, with its own keys, updates and backups |
| Safety of the images | the same: Dewdrop encrypts first, the storage only sees noise | the same |
| Good when | one app uses it | several apps or very many files |

Looked up in the homelab repo: there is no S3 server in the cluster. `store.py` has only a few functions (save, open, delete), so moving to
S3 later changes one small file. A volume of 20 GB holds roughly 10,000 images (estimate: 2 MB each).

**No backups.** Longhorn backs up every volume at night and copies that off-site, unless the volume has its own job label. This one gets the
labels `recurring-job.longhorn.io/source: enabled` and `recurring-job.longhorn.io/weekly-trim: enabled`, as the assistant's volumes have. So:

- a deleted image is really gone, there is no old copy anywhere;
- a lost volume means lost images. Longhorn still keeps three copies on different machines, so one broken disk is no problem;
- the prompts are next to the images (`images.db`), so they are not backed up either (Cédric, 2026-12-26). Before that day they were in Dewdrop's database.

### Who can read what

| Place | Can it read your prompt and image? |
|---|---|
| Database, image files, backups, even with the master key | no |
| Home network between gateway and PC | no |
| The engine on the PC | yes, in memory while it draws. Finished images leave its memory after a minute |
| Dewdrop, while you have it unlocked | yes. Same as chats |
| Inside the cluster, from Dewdrop to the gateway | no, TLS with our own certificates (`chat/ENCRYPTION.md`, "On the way") |
| Cloudflare | no: prompt, list and images go through the sealed channel (`chat/SPEC.md` §24) |

This is not end-to-end encryption: the engine has to see the prompt to draw it.
Also visible: how many images, when, and how big.

## 5. Restrictions: where they are

**One file: `imagegen/studio/rules.py`.** It runs on the server before a job is queued, so the page can't skip it. It has two parts.

**1. `ALWAYS`: no sexual images of children.** For everybody, also the admin. It is not a setting: no preset, right or list in the file switches it
off. It refuses when a prompt is sexual and also points to somebody under 18: a word, an age or a school class, in English or Dutch. Look-alike
letters and split-up words are made normal first. When in doubt it refuses. `tests/test_rules.py` holds it in place, and both files are in
`.agent-protected`, so the agent loop can't change them.

**2. `RULES`: your own rules, per person.** Empty at the start:

```python
# Every rule gets the job and returns None (fine) or a sentence that the person sees.
RULES = {
    "*": [],                                     # everybody
    # "brother": [max_side(1024), blocked_words("..."), max_per_day(20)],
}
```

**Only Cédric.** `OWNER_ONLY = True` in the same file: only the account of `ADMIN_USER` can open Images, also when somebody else has the right.
It goes to `False` when there is an automatic check of the finished image. That check gets its place in the same file, as a list `AFTER` that
runs before an image is saved.

**Editing photos** has a second fixed rule in `ALWAYS`: nothing sexual and no undressing, for anybody. The program can't see who is on a photo, how old they are or whether
they agreed. FLUX's usage policy asks the same for real people.

What the rules can't do: they read words, not pictures. A model can draw something nobody asked for, and a stubborn person can find a way around
a word list. That is why the image check comes before a second user.

Every other place where a limit could sit:

| Place | Limit | Can you change it? |
|---|---|---|
| The engine | none | – |
| The model | draws only what it learned; its maker filtered the training pictures | only with another model or an add-on |
| Dewdrop, the right `images` | who may use it: only Cédric while `OWNER_ONLY` is on | `rules.py`, then `python -m coder.cli user-rights NAME --add images` |
| Dewdrop, the lock | no images while the passkey lock is off | one check in the image route |
| `presets.toml` | largest size, most images at once (protects the video memory) | yes, plain text |
| The gateway | only Dewdrop may ask for images; not while an agent loop runs | `status/app.py` |
| The licences | see FINDINGS.md §4. Krea 2 **requires** a filter once others use it | choose another model |

## 6. The steps

Each step works on its own and can be undone. **Bold** = needs Cédric's yes at that moment.

| Step | What | Done when |
|---|---|---|
| **1. Encrypt the link to the PC** | install `pc/tls-front` (built and tested already). Restarts `coder` once | the gateway uses `https://`, chats work |
| **2. Test on the PC** | build the engine, download three models (about 31 GB), stop `coder`, make the test set below | we know the speed, memory and best model, and that no prompt is in a log or file |
| 3. The PC side | engine as a service, three-way switch, `ai off` and the CV stack stop it too | switching 10 times back and forth goes well, also after a reboot and with `ai off` |
| 4. The gateway | a list of models, the image route, progress, stop | tests; the chat and Uncensored tests still pass |
| 5. Storage, keys and rules | table, image keys, `store.py`, `rules.py` | tests: wrong key, moved file, lock on and off, deleted image |
| **6. The page, and live** | Images in Dewdrop with the right `images`, the volume in the homelab repo | you make a still life on your phone, and it opens only after Face ID |
| 7. Later, in this order | **the automatic check of finished images** (before anybody else may use it); "help me write this prompt" by `coder`; edit your own photos; train a style | – |

Steps 3 to 5 touch keys, the PC and what may run, so Claude writes those. Parts of the page can go to the agent loop.

### Test set for step 2

Each prompt twice: as an oil painting, and as a photo with the same light. Same seed for every model, names hidden while you choose.

1. Bread, a wedge of old cheese and a pewter jug on a white cloth, light from the left
2. Oysters, a peeled lemon with the peel hanging down, a half-full rummer glass
3. Grapes, figs and a split pomegranate in a Chinese porcelain bowl, dew on the skin
4. A cooked lobster on a silver dish, black background
5. A modern one: a kapsalon in its tray, painted as a 17th-century still life
6. A modern one: a cheeseburger and fries, one candle

I look at: does food look edible, are glass and silver right, is the light from one side, are there extra or melted objects.

## 7. Decisions

| Question | Answer |
|---|---|
| Folder or S3? | folder now, S3 when there is a reason |
| Back up the images? | no (Cédric, 2026-12-26) |
| Who may use it? | only Cédric, until finished images are checked automatically (Cédric, 2026-12-26) |
| Painting, photo, or both? | both in the test, then he chooses |
| Krea 2, although its licence asks for a content filter? | allowed by the licence as long as he is the only user and looks at every image himself. Test it; use it only if it is clearly better |
| How long does the image model stay loaded? | 10 minutes |

## 8. What can go wrong

- **The switch back is slow.** `coder` needs about 50 seconds, up to 110 (measured with Uncensored). Everybody who chats feels that.
- **Memory.** Large sizes may not fit in 12 GB. Step 2 finds the limit, and the presets keep to it.
- **The engine changes fast.** One pinned version; updating is a choice, with the test set as the check.
- **Both keys lost = images gone.** Same as the chats: no passkey and no recovery code, or no `VAULT_KEY`, and nobody can open them.
