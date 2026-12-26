# Image generation

Making pictures at home: our own page in Dewdrop, our own switch, our own encrypted storage, and one open-source engine on the
PC that does the drawing. No ComfyUI, no downloaded chat interface.

**Status (2026-12-26): the plan is agreed, building has started.**

| Step | State |
|---|---|
| 1. Encrypt the link to the PC | next |
| 2. Test the engine and models on the PC | to do |
| 3 to 6. Switch, gateway, storage and rules, page | to do |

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
- **First model:** FLUX 3 Image Klein. Krea 2 Turbo with a Dutch still-life style is tested next to it.
- **Switch:** `image` becomes a third choice next to `coder` and `uncensored`.
- **Rules:** one small file, `rules.py`. No sexual images of children, for anybody, always. Only Cédric can use it for now. See PLAN.md §5.
- **No backups** of the images.
