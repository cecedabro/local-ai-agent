"""The page on localhost with a real shell and an open session, to look at it in a browser. Never used in the image.
  .venv/bin/python tests/dev.py 8123   then open the address and run the printed line in the browser console."""
import sys
import tempfile
from pathlib import Path

import uvicorn

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
from fake_agent import KEY, Fake  # noqa: E402
from terminal.app import create_app  # noqa: E402
from terminal.config import Settings  # noqa: E402
from terminal.store import Store  # noqa: E402

port = int(sys.argv[1])
path = Path(tempfile.mkdtemp()) / "terminal.db"
store = Store(path)
conf = str(Path(__file__).parents[1] / "image" / "tmux.conf")
tmux = ["tmux", "-L", "terminal-dev", "-f", conf]
settings = Settings(origin=f"http://localhost:{port}", db_path=path, require_tailscale=False, agent_url=(fake := Fake()).url, hands_url=fake.url, approve_key=KEY,
                    command=[*tmux, "new-session", "-A", "-s", "main"],
                    capture=[*tmux, "capture-pane", "-p", "-J", "-S", "-2000", "-t", "main"])
print(f'document.cookie="terminal={store.new_session(b"dev", "test")}"', flush=True)
print("setup code: " + store.new_code(), flush=True)
uvicorn.run(create_app(settings, store), host="127.0.0.1", port=port)
