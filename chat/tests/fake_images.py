"""The fake gateway with an image engine behind it (chat/SPEC.md §22): one-colour pictures, for test_images.py and the browser tests. Human-owned."""
from __future__ import annotations

import base64
import io
import json
import threading
import time

import av
from PIL import Image

from fake_gateway import FakeGateway


def png(colour="red") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (640, 512), colour).save(out, "PNG")
    return out.getvalue()


def mp4(colour="green", size=(320, 192), sound=True, secret="") -> bytes:
    """One second in pieces, as the real engine sends it. VP9, because the browser of the tests has no H.264."""
    out = io.BytesIO()
    with av.open(out, "w", format="mp4", options={"movflags": "+empty_moov+default_base_moof+frag_keyframe"}) as c:
        if secret:
            c.metadata["comment"] = secret
        v = c.add_stream("libvpx-vp9", rate=8)
        v.width, v.height, v.pix_fmt = *size, "yuv420p"
        a = c.add_stream("aac", rate=48000, layout="mono") if sound else None
        for i in range(8):
            c.mux(v.encode(av.VideoFrame.from_image(Image.new("RGB", size, colour))))
        c.mux(v.encode(None))
        if a:
            for i in range(46):
                f = av.AudioFrame(format="fltp", layout="mono", samples=1024)
                f.planes[0].update(bytes(f.planes[0].buffer_size))
                f.sample_rate, f.pts = 48000, i * 1024
                c.mux(a.encode(f))
            c.mux(a.encode(None))
    return out.getvalue()


class Engine(FakeGateway):
    """The fake gateway with /v1/images and /v1/model?model=image."""

    def __init__(self) -> None:
        super().__init__()
        self.jobs, self.picks, self.hold, self.refuse = [], [], threading.Event(), None
        self.hold.set()
        self.video = b""
        self.pause = 0.0                         # seconds per step
        self.left = threading.Event()
        self.model = {"model": "image", "state": "ready", "stage": "", "elapsed_s": 0, "expected_s": 0, "detail": "", "progress": None, "mb": None, "total_mb": None}
        cls, me = self.server.RequestHandlerClass, self
        get, post = cls.do_GET, cls.do_POST

        def say(h, code, obj):
            body = json.dumps(obj).encode()
            h.send_response(code)
            h.send_header("Content-Length", str(len(body)))
            h.end_headers()
            h.wfile.write(body)

        def do_get(h):
            return say(h, 200, me.model) if h.path == "/v1/model?model=image" else get(h)

        def do_post(h):
            if h.path not in ("/v1/model", "/v1/images", "/v1/videos"):
                return post(h)
            body = json.loads(h.rfile.read(int(h.headers["Content-Length"])))
            if h.path == "/v1/model":
                me.picks.append(body["model"])
                return say(h, 202, me.model)
            me.jobs.append(body)
            if me.refuse:
                return say(h, *me.refuse)
            h.close_connection = True
            h.send_response(200)
            h.end_headers()

            def line(obj):
                h.wfile.write(f"data: {json.dumps(obj)}\n\n".encode())
                h.wfile.flush()
            pause = me.pause * (4 if "slowly" in body["prompt"] else 1)
            try:
                if pause:
                    for stage in ("queued", "loading", "preparing"):
                        line({"stage": stage})
                        time.sleep(pause * (5 if stage == "loading" else 1))
                for at in range(1, 9) if pause else (3,):
                    line({"stage": "sampling", "pass": 1, "at": at, "of": 8, "pc": {"gpu": 98, "vram": 11366, "vram_total": 12288, "watt": 325, "temp": 65, "read": 0}})
                    time.sleep(pause)
                while not me.hold.wait(0.05):
                    line({"stage": "sampling", "pass": 1, "at": 4, "of": 8})
                if h.path == "/v1/videos":
                    line({"image": 0, "of": 1, "mp4": base64.b64encode(me.video or mp4()).decode()})
                for n in range(body.get("count", 0)):
                    line({"image": n, "of": body["count"], "png": base64.b64encode(png()).decode()})
                line({"done": True})
            except OSError:
                me.left.set()
        cls.do_GET, cls.do_POST = do_get, do_post
