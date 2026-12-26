# The image engine on the PC

stable-diffusion.cpp's `sd-server`, built from source, behind the same front door as llama-server (`pc/tls-front`). It runs only while the model switch chose `image`.

| File | What |
|---|---|
| `build-engine.sh` | builds one pinned version, without its web page |
| `models.txt`, `fetch-models.sh` | which model files, with checksums; downloads what is missing |
| `image-server.service` | the service. Never enabled: only the switch starts it, so a reboot starts `coder` |
| `image.env.example` | the model folder and the model it starts with |

## Install (in WSL, from the repo)

As root, for videos (MP4): `apt-get install --no-install-recommends ffmpeg`. As the normal user:

```bash
imagegen/pc/build-engine.sh
```

```bash
imagegen/pc/fetch-models.sh
```

As root, while nothing uses the model. The switch first learns the third choice, the settings file last: from then on Dewdrop can use it.

```bash
install -m 0755 pc/model-switch/ai-model-swap /usr/local/sbin/ai-model-swap
install -m 0644 pc/model-switch/agent.py /opt/ai-model-switch/agent.py
install -m 0440 pc/model-switch/ai-model-switch.sudoers /etc/sudoers.d/ai-model-switch && visudo -cf /etc/sudoers.d/ai-model-switch
install -m 0755 pc/power/ai-ctl /usr/local/sbin/ai-ctl
install -m 0755 pc/gpu-gate/cv-gpu-swap /usr/local/sbin/cv-gpu-swap
sed "s/REPLACE_ME/<user>/g" imagegen/pc/image-server.service > /etc/systemd/system/image-server.service
systemctl daemon-reload && systemctl restart ai-model-switch
sed "s/REPLACE_ME/<user>/g" imagegen/pc/image.env.example > /etc/llama/image.env
```

`ai logs image` shows its log. There is never a prompt in it (checked at log level `info`; `debug` does write them).

## Undo

```bash
/usr/local/sbin/ai-model-swap coder
rm -f /etc/llama/image.env /etc/systemd/system/image-server.service && systemctl daemon-reload
```

Dewdrop then says that images are not set up. The rest can stay: without `image.env` the third choice is refused. The engine and models are in
`~/src/stable-diffusion.cpp` and `~/models/image`.

## A new model or style

1. A line in `models.txt` (checksum, size, folder/name, address), then `fetch-models.sh`. Folders: `diffusion_models/`, `text_encoders/`, `vae/`, `loras/`.
2. A few lines in [`../studio/presets.toml`](../studio/presets.toml). The tests check that every file it names is in `models.txt`.
