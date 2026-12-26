# Videos in Dewdrop

**Status (2026-12-26): Wan 2.2 is built and tested on the real GPU.** LTX-2.5 (with sound) is downloading and not tried yet; Cédric accepted its licence and use policy that day.
Images: [PLAN.md](PLAN.md), [FINDINGS.md](FINDINGS.md).

## 0. What was measured

RTX 3080 Ti 12 GB, WSL with 26 GB, engine `0d314cc`. 81 frames of 832 × 480 (5 s, 16 per second), Q4 files, the 4-step add-ons.

| Settings | Time | Least memory left | |
|---|---|---|---|
| 4 + 4 steps, no limits | 350 s | about 0 | decoding alone took 66 s |
| 2 + 2 steps, `--max-ram 17` | 581 s | 6 GB | read its files from disk over and over |
| 4 + 4 steps, `--max-ram 21`, decoding in pieces | 393 s | 1.8 GB | a little crisper, not worth the wait |
| 2 + 2 steps, `--max-ram 21`, decoding in pieces | 198 to 251 s | 2.4 GB | but sometimes it stood still for minutes, see below |
| **the same, with `GGML_CUDA_NO_PINNED=1`** | **173 s** | **2.8 GB** | what Dewdrop uses; 35 s per step, decoding 33 s |

**Standing still.** A 3-second video took 633 s once: the GPU idle, nothing read, and writing 4 KB to the disk took up to 10 s. The kernel said
`hv_vmbus: Failed to establish GPADL: err = 0xc0000044` (quota exceeded): WSL may pin only so much memory for the GPU, the engine asked for more, and each refusal blocks the link to
Windows, which the disk uses too. With `GGML_CUDA_NO_PINNED=1` it pins nothing: 116 s for the same video.

- The first one through the live Dewdrop and gateway (2026-12-26, before that setting): 198 s, 0.9 MB.
- 2 + 2 is what the add-ons are made for. A cat walking through a wet street: steady camera, natural steps, right reflections. The still life had letters on the jug that nobody asked for.
- A video is 0.4 to 2 MB. Finished videos and prompts are not in a log and not on the PC's disk: FFmpeg gets the frames through a pipe.
- The engine's MP4 is in pieces, of which an iPhone may not know the length. Dewdrop packs it again in memory (PyAV), takes the first picture for the list, and writes "Made with AI in Dewdrop" in it.

What follows is the plan as it was made before the tests.

## 1. The short answers

| Question | Answer |
|---|---|
| Does the PC need another swap mode? | **No.** The `image` mode starts stable-diffusion.cpp, and that same program also makes videos. Each job names its own model |
| Can it use the same code? | **Mostly.** Switch, queue, progress, Stop, encryption, storage and the page's list stay. New: a video job in the gateway, a video player, a few form fields |
| Does LTX-2.5's licence allow it? | **Yes, for private use, but no sexually explicit videos.** See §2 |
| Which model first? | **Wan 2.2**: no such limits, nothing to accept. LTX-2.5 second, for its sound |

## 2. Licences

Not legal advice. Read on 2026-12-26.

**LTX-2.5** ([licence](https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2_x), amended 2026-11-11, and the
[use policy](https://static.lightricks.com/legal/ltx-acceptable-use-policy.pdf) of 2026-11-03 that it makes part of itself):

- **Free** below $10M revenue a year (§2.1). They claim no rights in the videos (§5).
- **No sexually explicit content.** The policy forbids sex acts and fetish content, without an exception for private use or for adults. FLUX and Krea don't go this far.
- Also forbidden: harming minors, impersonating somebody without consent (deepfakes), deceiving people, graphic violence or gore for its own sake.
- **When you share a video, say that a machine made it** (Attachment A, 5).
- Watermarks and "made by AI" marks may not be removed or switched off (§6). FINDINGS.md §5 found no watermark in our engine. We do switch off its metadata, because that
  holds the prompt. Whether this rule asks more of us is not clear; writing a plain "made by AI" mark in the file, without the prompt, is the careful way.
- They may change the policy, and using the model after that counts as agreeing. A serious breach ends the licence: then delete the model. You pay the costs of a claim about breaking AI laws (§6).
- Downloading counts as accepting. **Cédric accepted the licence and the policy on 2026-12-26.**

**Wan 2.2** ([model page](https://huggingface.co/Wan-AI/Wan2.2-T2V-A14B)): Apache 2.0. The page adds that you are responsible for what you make and may not share
content that is illegal or harms people. The quick 4-step add-on is Apache 2.0 too.

**MiniMax H3** scores much higher, but its licence [excludes the EU](https://insiderllm.com/guides/local-ai-video-generation/). Not an option here.

## 3. The models

| | Wan 2.2 A14B | LTX-2.5 distilled | Wan 2.2 5B |
|---|---|---|---|
| Sound | no | **yes**, made together with the picture | no |
| Download | 28 GB | 42 GB, 29 GB after shrinking its text reader | 12.5 GB |
| Measured by others, per clip | 5.1 min on a 3060 12 GB, 1.9 on a 3090 | 4.7 min on a 3060, 1.6 on a 3090 | "under 9 min" for 5 s at 720p, says the maker |
| Recipe in our engine | yes | only for the slower "dev" version | yes |
| From a photo | needs a second set of files (about 22 GB) | same files | same files |

- Times: [InsiderLLM](https://insiderllm.com/guides/local-ai-video-generation/), with another program (ComfyUI). Our 3080 Ti has the 3060's memory and nearly the 3090's speed,
  so I expect something in between. Our engine can be slower.
- **Disk:** 242 GB free on F:. The images use 38 GB.
- **Memory: it doesn't have to fit in the 12 GB of the graphics card.** By default the engine keeps what fits on the card, the rest in normal memory, and then on disk. It brings the parts over
  when it needs them. Card and WSL together have 12 + 26 GB, against 28 GB of files for Wan, so it should fit. Two things only a test shows: how much room the frames themselves need
  on the card, and how much time the moving costs. The image service may not use swap; when memory runs out the engine stops, the PC does not get slow.

## 4. What stays and what changes

```
browser ─► Dewdrop ─► gateway ─► PC: `image` mode, the same sd-server
             │          │            /sdcpp/v1/img_gen   images (now)
             │          │            /sdcpp/v1/vid_gen   videos (new)
             │          └ one queue; progress and Stop are the same calls for both
             └ rules.py ─► job ─► encrypt ─► the same folder and table
```

| Part | Stays | Changes |
|---|---|---|
| `pc/model-switch`, `ai off`, CV stack | all of it | nothing |
| `imagegen/pc` | service, key, download script | new lines in `models.txt`; `ffmpeg` on the PC; nothing else |
| `status/app.py` | clients, queue, switching, progress, Stop | `video_job()` next to `image_job()`, and passing on one video in place of a list of images |
| `studio/engine.py`, `presets.toml` | reading the choices, the stream | `kind = "video"`, seconds, frames per second; the second model file and add-ons of Wan |
| `studio/rules.py` | **both fixed rules, unchanged** | only the words: "images" becomes "images and videos" |
| `studio/store.py`, the database | a random key per item, the two-key lock, no backup | nothing in the encryption; the settings say that it is a video |
| `chat/coder/images.py` | one job at a time, encrypting, deleting | the thumbnail comes from the first frame; the right file type |
| The page | list, progress card, "Use these settings", delete | an Image / Video choice, a length menu, a player; the security header must allow `media-src blob:` |

**Why `ffmpeg`:** without it the engine writes WebM without sound, or AVI, which browsers don't play. With it, it writes MP4 (H.264 and AAC), which iPhones play. By the engine's guide the finished
video goes through memory, not through a file. Test this: no video may be left on the PC.

**Waiting is fine:** Cédric is practically the only one who uses Dewdrop (2026-12-26). Still, one video at a time, and the page says how long it will take.
The gateway stops a job after 15 minutes; that limit goes up if the tests ask for it.

## 5. Rules

- **Text only:** the same limits as images: no sexual videos of children, for anybody.
- **Starting from a photo:** the same stricter rule as editing a photo, for anybody: nothing sexual, no undressing. It already looks at `photo`, so it works for videos too.
- **The same prompt rules as images, for every model** (Cédric, 2026-12-26). LTX-2.5's licence goes further and forbids explicit content. That is his to keep to; the text under the model's name says so.
- **Sound:** LTX can let people talk. With a photo of a real person that is a deepfake with a voice. So photos with LTX come last, and first without sound.
- **Only Cédric**, as for images. A check of finished videos has to look at several frames, so it comes after the one for images.

## 6. The steps

Each step can be undone. **Bold** = needs Cédric's yes at that moment.

| Step | What | Done when |
|---|---|---|
| **1. Try Wan on the PC** | download 28 GB, install `ffmpeg`, make six short test videos | we know the time, the memory, whether an iPhone plays them, and whether they are any good |
| **2. Try LTX-2.5** | accept its licence, download, shrink the text reader, the same test | the same, and whether the fast version works with our engine |
| 3. Choose | look at both together | one or two models in `presets.toml`, or we stop here |
| 4. Gateway and rules | `video_job()`, progress, Stop | tests; the image and chat tests still pass |
| 5. Dewdrop | saving, thumbnail, Image / Video choice, player | tests in a browser at phone size |
| **6. Live** | merge | a video made on the phone, which opens only after Face ID |
| 7. Later | start from a photo; make a video of a picture you made | the photo rule is tested with videos |

**Stop after step 1 or 2 when** a clip takes more than 10 minutes, doesn't fit in memory, or isn't worth looking at. Then nothing in Dewdrop has changed.

Test set: a candle flickering next to a cheese and a pewter jug · steam from a bowl of soup · waves on a beach · a cat walking through an alley in the rain · a street with bicycles ·
wine poured into a glass. Same seed, 5 seconds, 768 × 512 (Wan: 832 × 480).

## 7. Decisions

| Question | Proposal |
|---|---|
| Accept LTX-2.5's licence and policy? | yes, by Cédric, 2026-12-26 |
| Its own page or part of Images? | part of Images: same list, same lock |
| How long do videos stay? | like images: until you delete them, no backup. The volume is 20 GB; a clip should be a few MB (estimate, step 1 measures it) |
