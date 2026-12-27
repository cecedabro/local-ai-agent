# Pictures in bulk, for Claude sessions

Cédric's own image models on his PC, for things like icons and illustrations. Costs nothing but time on his graphics card.

```bash
dewdrop-pictures options
```

```bash
dewdrop-pictures make list.txt out/ --model z-image --around "{item}, alone, centred, seen from slightly above. 17th-century Dutch oil painting, one soft light from the left, plain very dark brown background, no text."
```

`list.txt`, one picture per line; each becomes `out/<name>.png`:

```
# name: description
lemon: a single whole lemon
egg: one brown egg
```

- **Start with a few**, look at them, show them to Cédric, then do the rest. Look at every picture before you use it.
- **Going on and doing over:** what is already in the folder is skipped. To make one again, delete that file and run the same command, with another `--seed` if you want a different one.
- **A set that looks alike:** the same model, size, steps, seed (7 unless you say otherwise) and text around it. Or make one good picture and change it: `--photo out/lemon.png` with
  descriptions like `an onion instead of the lemon, same light and background` (FLUX.2 Klein).
- **Run it in the background.** A picture takes about 4 seconds (`flux2-klein`), 8 (`z-image-turbo`) or 28 (`z-image`, the most like a painting). Loading a model comes on top.
- **One list at a time.** Chats and Cédric's own pictures go first. The PC must be on; after two failures in a row the command stops, and later goes on where it was.
- **Sizes:** 1024 × 1024 unless you choose another. No transparent background: use the background colour of your page, or cut it out.
- **Don't name a camera or a lens** in the text: the model draws one.
- **Rules:** the fixed rules of Dewdrop hold here too (`studio/rules.py`), on the server. If a text is refused, don't look for a way around it.
- **Licence:** only models with Apache 2.0, which asks nothing about the pictures. Not legal advice.
- **The key** is in the keychain of this Mac (`dewdrop-pictures`); the command takes it from there. Never print it or write it down. It gives access to nothing else in Dewdrop.

How it works: `chat/SPEC.md` §25. A new key: `openssl rand -hex 32` in the cluster's secret and in the keychain, then restart the pod.
