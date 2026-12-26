# Image generation

Making pictures at home: our own page in Dewdrop, our own switch, our own encrypted storage, and one open-source engine on the
PC that does the drawing. No ComfyUI, no downloaded chat interface.

**Status (2026-12-26): built, and tested on the real GPU.** Only Cédric can use it, until finished images are checked automatically.

| Measured with Z-Image Turbo, 8 steps | |
|---|---|
| 1024 × 1024, first image after a switch | 13 s |
| 1024 × 1024, next one | 7 s |
| four at once | 21 s |
| 1536 × 1536 | 22 s, 11.7 of 12 GB |
| switch from `coder` to images | 1 s (the model loads with the first image) |
| back to `coder` | 10 s, over a minute when its file is no longer in memory |

Still to do: compare FLUX 3 Klein and Krea 2 (both have a licence that Cédric has to accept first), the automatic check of finished images, and sealing images on
their way through Cloudflare. See PLAN.md §6.

| Read this | To learn |
|---|---|
| [PLAN.md](PLAN.md) | what we build, how it fits, how images are encrypted, where restrictions live, the steps, the decisions |
| [FINDINGS.md](FINDINGS.md) | the hardware, the models compared, licences, speeds, and where each fact comes from |

## In short

```
your browser ─► Dewdrop ─► gateway (status service) ═► PC: image engine
                   │         one queue, one GPU          takes coder's place while you draw
                   ├─ rules.py: the restrictions, one file
                   └─ encrypted images: open only with your passkey AND the master key from OpenBao
```

- **Engine:** stable-diffusion.cpp. It is to pictures what llama.cpp is to text: one program, built from source, no Python.
- **First model:** Z-Image Turbo (Apache 2.0: free for everything). A new one is a few lines in [`studio/presets.toml`](studio/presets.toml).
- **Switch:** `image` becomes a third choice next to `coder` and `uncensored`.
- **Rules:** one small file, `rules.py`. No sexual images of children, for anybody, always. Only Cédric can use it for now. See PLAN.md §5.
- **No backups** of the images.
