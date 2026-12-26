# Model switch: `coder` / `uncensored` / `image`

Lets Dewdrop's Uncensored profile load another model in llama-server (status/SPEC.md §17, chat/SPEC.md §19), and its Images page put the image engine in
llama-server's place (status/SPEC.md §19). The engine itself: [imagegen/pc](../../imagegen/pc/README.md).

```
Dewdrop ─► gateway (status service) ◄─ poll every 2 s ─ agent.py (user ai-model, WSL)
                                                          └ sudo -n ai-model-swap uncensored|image|coder|beat ─► llama-server or image-server
```

- Only outgoing calls from the PC: no open port, no firewall or portproxy change.
- The choice is a file in `/run`, so a reboot always starts with `coder`. `ai off` and the CV stack win over it.
- llama-server and image-server never run together: systemd stops one before it starts the other (`Conflicts=`).
- A model without its file in `/etc/llama` (`uncensored.env`, `image.env`) is reported as not set up.
- A model that fails to start (or isn't ready after 5 minutes) is replaced by `coder` again.

## Install (in WSL, as root, from the repo)

Do it while AI is on and nothing runs. Check the model by hand first (speed, VRAM under ~11.9 GB):
a spill to shared memory makes it ~10x slower.

```bash
useradd --system --no-create-home --shell /usr/sbin/nologin ai-model
install -d /opt/ai-model-switch && install -m 0644 pc/model-switch/agent.py /opt/ai-model-switch/agent.py
install -m 0755 pc/model-switch/ai-model-swap /usr/local/sbin/ai-model-swap
install -m 0440 pc/model-switch/ai-model-switch.sudoers /etc/sudoers.d/ai-model-switch && visudo -cf /etc/sudoers.d/ai-model-switch
sed "s/REPLACE_ME/<user>/g" pc/model-switch/uncensored.env.example > /etc/llama/uncensored.env
# STATUS_URL and STATUS_TOKEN: the same two values as in /etc/cv-gate/gate.env; llama-server's own key, to ask which model runs
install -m 0640 -g ai-model /dev/null /etc/llama/model-switch.env
grep -E '^STATUS_(URL|TOKEN)=' /etc/cv-gate/gate.env > /etc/llama/model-switch.env
echo "LLAMA_API_KEY=$(cat /etc/llama/api-key)" >> /etc/llama/model-switch.env
# the new unit reads /run/ai-model/override.env
sed "s/REPLACE_ME/<user>/g" pc/llama/llama-server.service > /etc/systemd/system/llama-server.service
install -m 0644 pc/model-switch/ai-model-switch.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now ai-model-switch
```

## Undo

```bash
systemctl disable --now ai-model-switch
/usr/local/sbin/ai-model-swap coder
rm -rf /opt/ai-model-switch /usr/local/sbin/ai-model-swap /etc/sudoers.d/ai-model-switch /etc/systemd/system/ai-model-switch.service /etc/llama/uncensored.env /etc/llama/model-switch.env
userdel ai-model; systemctl daemon-reload
```

`EnvironmentFile=-/run/ai-model/override.env` in the llama-server unit is harmless when the file is missing.
