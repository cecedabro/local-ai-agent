# Findings

Looked up and measured on 2026-12-26. "Measured here" = read from our own machines. "Published" = somebody else's test, with the
source at the bottom. "Estimate" = calculated, not tested. What we measured on our own PC
since then is in [README.md](README.md).

## 1. The hardware

| Machine | Measured here | Good for images? |
|---|---|---|
| PC, RTX 3080 Ti 12 GB, i7-8700K, 32 GB RAM (26 GB for WSL) | `coder` uses 11.7 of 12.3 GB video memory | **Yes, when `coder` steps aside** |
| k3s-gpu-01, GTX 1070 8 GB | 2.7 GB free; runs the assistant's model and Jellyfin | No |
| Other nodes | about 8 GB RAM, no GPU | No |

- **Both at once does not fit.** Making room for an image model would push most of `coder` to the processor.
- **Disk:** WSL says 697 GB is free, but it lives on F:, which has 91 GB. That is the real limit.
- The 3080 Ti is close to an RTX 3090 in speed, with half the memory. 8-bit files (INT8) suit it. FP8 and NVFP4 files are made for newer cards.

## 2. The models

Quality = Artificial Analysis score, blind votes by people, open models only. Higher is better.

| Model | Quality | Files we need | Licence | Verdict for us |
|---|---|---|---|---|
| **FLUX 3 Image Klein** | 1037 | 11.0 GB | free under $5M a year; see §4 | **First choice.** Fast, realistic, also edits photos |
| **Krea 2 Turbo** | 1018 (*) | 12.3 GB (Q4) | free under $1M a year, **requires a content filter** | **Test it.** Often named for realism; has Dutch still-life styles |
| **Z-Image Turbo** | 935 | 12.2 GB | Apache 2.0, no strings | **Fallback** if a licence is a problem |
| Qwen-Image-2.1 | 1046 | 17.3 GB | research and evaluation only | Good, but the licence does not suit daily use |
| Ming-Image-0.2-Design | 1094 | 19 GB or more | MIT | Made for posters and web design; heavy |
| Ideogram 4.6 dev | not listed | 19.3 GB | own licence, not read | Heavy; strong at design and text |
| Chroma1-HD | not listed | about 13 GB | Apache 2.0 | Open by design, from 2025, about 40 steps |
| FLUX.2 dev, MiniMax H3-Image | 1000, 1064 | 33 GB and up | various | Too big |

(*) The list calls it "Krea 2 Medium Turbo"; probably the same model, not confirmed.

### Speed for one 1024×1024 image

| Model | RTX 3090 (published) | RTX 3060 12 GB (published) | Our 3080 Ti (estimate) |
|---|---|---|---|
| FLUX 3 Image Klein INT8, 15 steps | 4.0 s | 10.4 s | 4 to 6 s |
| Z-Image Turbo, 8 steps | 7.2 s | 19.4 s | 7 to 10 s |
| Krea 2 Turbo Q4, 8 steps | not tested | 50.3 s | about 20 s |

Measured in ComfyUI with the prompt already read. Our engine is another program, so expect differences.

## 3. Realism, and food like the old Dutch masters

**Nobody has published a test of food or still lifes with these models.** What there is:

- One reviewer, 24 prompts, one image each: Krea 2 Turbo 7.96, FLUX 3 Klein 7.38, Qwen 6.38, Z-Image Turbo 6.00 out of 10.
- Another guide picks Z-Image Turbo for photo realism, but says itself that it compared no quality.

So we test it ourselves (PLAN.md, step 2).

**Style add-ons (LoRA):** a small file that teaches a model one style. Our engine can load them. The ones that fit best are for Krea 2:

| Add-on | For | What |
|---|---|---|
| [Willem van Aelst](https://civitai.com/models/2852543) | Krea 2 | trained on this 17th-century still-life painter's work: dark background, silver, fruit, banquets |
| [Vanitas Junk](https://civitai.com/models/3076407) | Krea 2 | modern food and packaging painted as a Dutch still life; old varnish and fine cracks |
| [Pieter Claesz](https://civitai.com/models/106481) | SDXL (older) | breakfast pieces: bread, cheese, pewter |

I found none for FLUX 3 Klein. It may not need one: "Dutch masters" is a style every model has seen a lot. If it does, we can train
our own: the paintings are out of copyright.

**One thing to decide:** a *painting* of food (brush strokes, varnish) and a *photo* of food with that light (one window, black
background) are two different looks. The test does both.

## 4. Licences, in plain words

Not legal advice. All read in full on 2026-12-26: [Krea's licence](https://cdn.jsdelivr.net/gh/krea-ai/krea-2@db3984fbc6e13b34c0064990fc2d95ac64d00058/assets/hf_samples/LICENSE.pdf)
and [use policy](https://www.krea.ai/krea-2-use-policy), [FLUX's use policy](https://bfl.ai/legal/usage-policy), and FLUX's licence from public copies of the
model (four were identical), because the official page is behind a sign-in. **Cédric accepted both licences and policies on 2026-12-26.**

- **FLUX 3 Klein:** private use is free, and they claim no ownership of the pictures. Selling pictures is allowed under $5M a year, but then you must
  filter them or review them before sharing (§2e). Not clear about letting somebody else use your setup.
- **Krea 2:** private use is free and the pictures are yours. §4.2 asks for a content check from **everybody**, also in private; a prompt filter and
  checking by hand both count. So: Cédric looks at every picture himself, and nobody else uses it until finished pictures are checked by a program.
- **Both forbid:** sexual images of minors, sexual images of real people without consent, deepfakes meant to deceive, harassment, fraud, military use,
  surveillance, breaking the law or somebody's rights, removing watermarks. Both can be ended by the maker, and you pay the costs of a claim about your use.
- **Qwen-Image-2.1:** research and evaluation only.
- **Z-Image, Chroma:** Apache 2.0, do what you like.

## 5. "Uncensored" image models

An image model cannot refuse. It draws what it has learned.

- Our engine has **no filter and no watermark** (searched the source code, commit `0d314cc`).
- "Uncensored" text encoders change nothing you can see: 81 of 90 sensitive test images as asked, against 80 with the normal one
  (published by their own makers).
- What a model never learned, only another model or training can add.

## 6. The engine

[stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp), by the same community as llama.cpp and on the same base (ggml).

- Runs every model in the tables above, straight from the files.
- No ready-made CUDA version for Linux, so we build it, as we do with llama.cpp. Its fast attention works from the RTX 30 series on.
- Has an API key, real progress per step, and cancel.
- **Watch out:** it writes your prompt into every image file. `--disable-image-metadata` turns that off.
- **Watch out:** its debug log prints prompts. The normal log level showed none in the code; step 2 checks it for real.
- **Watch out:** it also has routes that run scripts and show files. Our gateway passes on only what we need.
- It changes fast ("may change between releases"), so we pin one version.

## Sources

- Scores: [Artificial Analysis, open models](https://artificialanalysis.ai/image/leaderboard/text-to-image/open-weights)
- Speeds on the 3060 and 3090: [InsiderLLM](https://insiderllm.com/guides/best-photorealism-checkpoints-local-image-generation/)
- The 24-prompt test (FrameLab), quoted in: [dev.to](https://dev.to/furkangozukara/best-local-ai-image-model-2026-6-tested-on-text-edits-and-vram-3l6d)
- [FLUX 3 Image Klein](https://bfl.ai/blog/flux-3-image-klein), [Krea 2 files](https://huggingface.co/Comfy-Org/Krea-2),
  [Z-Image Turbo files](https://huggingface.co/Comfy-Org/Z-Image-Turbo), [Qwen-Image-2.1](https://huggingface.co/Qwen/Qwen-Image-2.1),
  [Ming-Image](https://huggingface.co/inclusionAI/Ming-Image-0.2-Design), [Chroma1-HD](https://huggingface.co/lodestones/Chroma1-HD)
- Uncensored encoder test: [AtomicChat](https://huggingface.co/AtomicChat/FLUX-3-Image-Klein-TE-Uncensored-GGUF)
