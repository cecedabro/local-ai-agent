"""One program on a pseudo-terminal, read and written without blocking the event loop."""

from __future__ import annotations

import asyncio
import fcntl
import os
import pty
import signal
import struct
import subprocess
import termios


class PtySession:
    """A pseudo-terminal makes a program think that it talks to a real screen and keyboard."""

    def __init__(self, command: list[str], cols: int, rows: int) -> None:
        self.master, slave = pty.openpty()
        self.resize(cols, rows)
        env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "ORIGIN", "TERMINAL_DB")}
        env |= {"TERM": "xterm-256color", "COLORTERM": "truecolor"}

        def control_tty() -> None:
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)

        try:
            self.proc = subprocess.Popen(
                command,
                stdin=slave,
                stdout=slave,
                stderr=slave,
                env=env,
                cwd=os.path.expanduser("~"),
                start_new_session=True,
                preexec_fn=control_tty,
            )
        except BaseException:
            os.close(self.master)
            raise
        finally:
            os.close(slave)
        os.set_blocking(self.master, False)

    def resize(self, cols: int, rows: int) -> None:
        """Tells the program how large the screen is. Strange sizes are brought back to something sensible."""
        cols, rows = max(2, min(cols, 500)), max(2, min(rows, 300))
        fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    async def _ready(self, write: bool) -> None:
        """Waits until there is something to read, or room to write."""
        loop = asyncio.get_running_loop()
        done = loop.create_future()
        add, remove = (loop.add_writer, loop.remove_writer) if write else (loop.add_reader, loop.remove_reader)
        add(self.master, lambda: done.done() or done.set_result(None))
        try:
            await done
        finally:
            remove(self.master)

    async def read(self) -> bytes:
        """The next output; b"" when the program has ended."""
        while True:
            try:
                return os.read(self.master, 65536)
            except BlockingIOError:
                await self._ready(write=False)
            except OSError:  # Linux: EIO once the other side is closed
                return b""

    async def write(self, data: bytes) -> None:
        while data:
            try:
                data = data[os.write(self.master, data) :]
            except BlockingIOError:
                await self._ready(write=True)

    async def close(self) -> None:
        """Ends the tmux client, not the tmux session: the shell inside keeps running."""
        os.close(self.master)
        for sig in (signal.SIGHUP, signal.SIGKILL):
            if self.proc.poll() is not None:
                break
            try:
                os.killpg(self.proc.pid, sig)
            except (ProcessLookupError, PermissionError):  # already gone (macOS says the second)
                pass
            for _ in range(20):
                if self.proc.poll() is not None:
                    break
                await asyncio.sleep(0.05)
        self.proc.poll()
