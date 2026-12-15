#!/usr/bin/python3
"""Video worker of the Web Demo: straight-line three-element GStreamer pipeline (pandorayolov5preproc/infer/post) for up to 16 streams, served as RTSP.

The pipeline decodes every input in hardware, runs one pandorayolov5preproc/infer/post chain for each model and precision in use, draws the
boxes, and encodes two H.264 streams in hardware. A stream without a model goes straight from its decoder to the
outputs:
  rtsp://<device>:<rtsp-port>/overview  all streams in one grid, 1920x1080
  rtsp://<device>:<rtsp-port>/zoom      the selected stream at its own resolution
demo/gstreamer/server.py starts it with the system Python, which has the GStreamer bindings (python3-gi); the Demo's
virtual environment does not. Control and statistics are served on 127.0.0.1 only, for the server to relay:
  GET /stats          JSON: state, per-stream frames, analyses and objects, output frames and bytes, CPU, memory, pipeline
  POST /select?i=N         show stream N on /zoom
  POST /interval?value=N   update interval on active preproc elements
  POST /stop          end the pipeline and exit

`video_worker.py --probe FILE OUT.h264` checks an upload and writes its H.264 stream for looping.
"""
import argparse
import json
import os
import resource
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstApp", "1.0")
gi.require_version("GstPbutils", "1.0")
gi.require_version("GstRtspServer", "1.0")
gi.require_version("GstVideo", "1.0")
from gi.repository import GLib, Gst, GstApp, GstPbutils, GstRtspServer, GstVideo  # noqa: F401  (GstApp: appsink samples)

ROOT = Path(__file__).resolve().parents[2]
MAX_STREAMS = 16
INTERVAL_MIN = 0
INTERVAL_MAX = 1000
DEFAULT_INTERVAL = 0
LIVE_QUEUE = "queue max-size-buffers=1 leaky=downstream"
OVERVIEW = (1920, 1080)
QUEUE = "queue max-size-buffers=2 max-size-bytes=0 max-size-time=0"
# Hardware H.264 encoder settings: constant bit rate and an IDR frame every 30 frames, so players can join
# within about a second. These property names are those of qtic2venc on this image.
ENCODE_QTI = "control-rate=constant idr-interval=30 target-bitrate={bitrate}"
ENCODE_V4L2 = "extra-controls=controls,video_bitrate={bitrate}"
OUTPUTS = {"overview": 8_000_000, "zoom": 6_000_000}


def board_profile():
    """Element names and options from gstreamer/basics/profile.sh, the one place they are kept."""
    keys = ["BOARD_STACK", "H264_DEC", "H264_ENC", "HW_CAPS", "COMPOSER", "COMPOSER_OPTS", "COMPOSER_BG"]
    script = '. "$1"; ' + "; ".join(f'printf "%s\\n" "${k}"' for k in keys)
    out = subprocess.run(["bash", "-c", script, "_", str(ROOT / "gstreamer/basics/profile.sh")],
                         capture_output=True, text=True, check=True).stdout.split("\n")
    return dict(zip(keys, out))


def probe(source, target):
    """Checks that SOURCE is an H.264 video up to 1920x1088 and writes its byte stream to TARGET."""
    Gst.init(None)
    try:
        info = GstPbutils.Discoverer.new(10 * Gst.SECOND).discover_uri(Gst.filename_to_uri(str(source)))
    except GLib.Error:
        return {"error": "Not a readable video file"}
    videos = info.get_video_streams()
    if not videos:
        return {"error": "The file has no video"}
    v = videos[0]
    if not v.get_caps().to_string().startswith("video/x-h264"):
        return {"error": "Only H.264 video is supported"}
    if v.get_width() > 1920 or v.get_height() > 1088:
        return {"error": "Use video up to 1920x1080"}
    num, den = v.get_framerate_num(), v.get_framerate_denom()
    if not num or not den:
        num, den = 30, 1
    pipe = Gst.parse_launch(f'filesrc location="{source}" ! qtdemux ! h264parse config-interval=-1 '
                            f'! video/x-h264,stream-format=byte-stream,alignment=au ! filesink location="{target}"')
    pipe.set_state(Gst.State.PLAYING)
    msg = pipe.get_bus().timed_pop_filtered(120 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
    pipe.set_state(Gst.State.NULL)
    if msg is None or msg.type != Gst.MessageType.EOS:
        return {"error": "Could not read the H.264 stream (use an mp4 file)"}
    return {"width": v.get_width(), "height": v.get_height(), "framerate": f"{num}/{den}",
            "seconds": round(info.get_duration() / Gst.SECOND, 1)}


class Output:
    """One RTSP mount fed with the H.264 access units of one appsink; every client shares the same media."""

    def __init__(self, server, mount):
        self.sources = []
        self.frames = self.bytes = 0
        self.lock = threading.Lock()
        factory = GstRtspServer.RTSPMediaFactory()
        factory.set_launch("( appsrc name=src is-live=true format=time do-timestamp=true "
                           "caps=video/x-h264,stream-format=byte-stream,alignment=au "
                           "! h264parse ! rtph264pay name=pay0 pt=96 config-interval=-1 )")
        factory.set_shared(True)
        factory.connect("media-configure", self.on_media)
        server.get_mount_points().add_factory(f"/{mount}", factory)

    def on_media(self, factory, media):
        src = media.get_element().get_by_name("src")
        with self.lock:
            self.sources.append(src)
        media.connect("unprepared", lambda m: self._drop(src))

    def _drop(self, src):
        with self.lock:
            if src in self.sources:
                self.sources.remove(src)

    def on_sample(self, sink):
        buf = sink.emit("pull-sample").get_buffer()
        self.frames += 1
        self.bytes += buf.get_size()
        with self.lock:
            sources = list(self.sources)
        for src in sources:
            copy = buf.copy()
            copy.pts = copy.dts = Gst.CLOCK_TIME_NONE   # the RTSP media stamps buffers on arrival
            src.emit("push-buffer", copy)
        return Gst.FlowReturn.OK


class Worker:
    def __init__(self, config):
        self.config = config
        self.inputs = config["inputs"][:MAX_STREAMS]
        self.n = len(self.inputs)
        self.detectors = config["detectors"]
        self.interval = int(config.get("interval", DEFAULT_INTERVAL))
        self.objects = [0] * self.n
        self.analyses = [0] * self.n
        self.frames = [0] * self.n
        self._hud_last_t = None
        self._hud_last_frames = [0] * self.n
        self._hud_last_analyses = [0] * self.n
        self.zoom = 0
        self.pipeline = None
        self.outputs = {}
        self.state, self.error = "starting", None
        self.loop = GLib.MainLoop()
        self.exit = threading.Event()          # set by POST /stop
        self.profile = board_profile()
        self.pipeline_text = self.describe()

    def describe(self):
        p, c = self.profile, self.config
        g = 1
        while g * g < self.n:
            g += 1
        self.grid = g
        tw, th = OVERVIEW[0] // g // 2 * 2, OVERVIEW[1] // g // 2 * 2
        # textoverlay renders in-place on video/x-raw NV12; with memory:GBM it attaches
        # meta:GstVideoOverlayComposition caps that qtivcomposer rejects.
        hw = p["HW_CAPS"]
        nv12 = "video/x-raw,format=NV12"
        enc_tpl = ENCODE_QTI if p["H264_ENC"] == "qtic2venc" else ENCODE_V4L2
        enc = {name: f"{p['H264_ENC']} {enc_tpl.format(bitrate=rate)} ! h264parse config-interval=-1 "
                     f"! video/x-h264,stream-format=byte-stream,alignment=au "
                     f"! appsink name={name} sync=true max-buffers=4 drop=false emit-signals=true"
               for name, rate in OUTPUTS.items()}
        parts = [f"pandorayolov5preproc name=pre{k} interval={self.interval} ! {QUEUE} "
                 f"! pandorayolov5infer name=inf{k} model=\"{d['model']}\" precision={d['precision']} ! {QUEUE} "
                 f"! pandorayolov5post name=post{k} class-id={d['class_id']} score-threshold={c['score_threshold']} post-messages=true"
                 for k, d in enumerate(self.detectors)]
        pad_fmt = (
            (lambda i: f"sink_{i}::position=<{(i % g) * tw},{(i // g) * th}> sink_{i}::dimensions=<{tw},{th}>")
            if p["COMPOSER"] == "qtivcomposer"
            else (lambda i: f"sink_{i}::xpos={(i % g) * tw} sink_{i}::ypos={(i // g) * th} sink_{i}::width={tw} sink_{i}::height={th}")
        )
        bg = p.get("COMPOSER_BG") or "0"
        parts += [f"{p['COMPOSER']} name=mix background={bg} {p['COMPOSER_OPTS']} " + " ".join(
                     pad_fmt(i) for i in range(self.n))
                 + f" ! {hw},width={OVERVIEW[0]},height={OVERVIEW[1]} ! {QUEUE} ! {enc['overview']}",
                 # The zoom picks one stream; a second hardware encoder encodes it.
                 # The hardware encoder stalls when its input caps change mid-stream, as when the zoom
                 # switches from a 24 fps to a 25 fps stream. capssetter states one frame rate for every
                 # stream; the frames and their timestamps are untouched. No queue before the encoder: the
                 # hardware decoders reuse their few output buffers, and a frame held too long on this
                 # branch is overwritten by a later one (the zoom then jumps back and forth).
                 (f"input-selector name=sel sync-streams=false ! capssetter caps=video/x-raw,framerate=30/1 "
                  f"! {enc['zoom']}")]
        for i, item in enumerate(self.inputs):
            if item["kind"] == "file":
                src = (f'multifilesrc name=src{i} loop=true '
                       f'caps="video/x-h264,stream-format=byte-stream,framerate={item["framerate"]}" '
                       '! h264parse ! identity sync=true')
            elif item["kind"] == "rtsp":
                src = f"rtspsrc name=src{i} protocols=tcp latency=200 ! rtph264depay ! h264parse"
            else:
                src = f"rtmp2src name=src{i} ! flvdemux ! h264parse"
            k = item["detector"]
            in_q = LIVE_QUEUE if item["kind"] in ("rtsp", "rtmp") else QUEUE
            detect = "" if k is None else f"pre{k}.sink_{i} post{k}.src_{i} ! {QUEUE} ! pandoraoverlay ! "
            hud = (f'textoverlay name=hud{i} text="" halignment=right valignment=top '
                   f'shaded-background=true font-desc="Sans, Bold 22" ! ')
            parts.append(f"{src} ! {QUEUE} ! {p['H264_DEC']} ! {nv12} ! {in_q} ! {detect}{hud}tee name=t{i} "
                         f"t{i}. ! {QUEUE} ! mix.sink_{i} t{i}. ! {QUEUE} ! sel.sink_{i}")
        return " ".join(parts)

    def on_stream(self, index):
        def probe(pad, info):
            self.frames[index] += 1
            return Gst.PadProbeReturn.OK
        return probe

    def size(self, index):
        """Width and height of stream INDEX, or None before its first frame."""
        tee = self.pipeline.get_by_name(f"t{index}") if self.pipeline is not None else None
        caps = tee.get_static_pad("sink").get_current_caps() if tee is not None else None
        if caps is None:
            return None
        s = caps.get_structure(0)
        return s.get_int("width")[1], s.get_int("height")[1]

    def select(self, index):
        """Shows stream INDEX on /zoom; returns an error text when that is not possible."""
        if not 0 <= index < self.n:
            return "No such stream"
        # The zoom encoder cannot change picture size mid-stream, so only streams of the zoom's size qualify.
        current, wanted = self.size(self.zoom), self.size(index)
        if current and wanted and current != wanted:
            return (f"Stream {index + 1} is {wanted[0]}x{wanted[1]}; the zoom shows streams of "
                    f"{current[0]}x{current[1]} only. Make it input 1 to zoom on streams of its size.")
        self.zoom = index
        GLib.idle_add(self._select, index)
        return None

    def _select(self, index):
        self.sel.set_property("active-pad", self.sel.get_static_pad(f"sink_{index}"))
        # Ask the zoom encoder for a key frame, so players show the new stream at once.
        event = GstVideo.video_event_new_upstream_force_key_unit(Gst.CLOCK_TIME_NONE, True, 0)
        self.pipeline.get_by_name("zoom").send_event(event)
        return False

    def set_interval(self, value):
        """Updates interval on every pandorayolov5preproc element while the pipeline is running."""
        if not INTERVAL_MIN <= value <= INTERVAL_MAX:
            return f"Interval must be between {INTERVAL_MIN} and {INTERVAL_MAX}"
        if self.pipeline is None or self.state in ("stopped", "error"):
            return "The pipeline is not running"
        self.interval = int(value)
        GLib.idle_add(self._set_interval, self.interval)
        return None

    def _set_interval(self, value):
        if self.pipeline is not None:
            for k in range(len(self.detectors)):
                pre = self.pipeline.get_by_name(f"pre{k}")
                if pre is not None:
                    pre.set_property("interval", value)
        return False

    def _update_hud(self):
        if self.pipeline is None or self.state in ("stopped", "error"):
            return False
        now = time.monotonic()
        frames = list(self.frames)
        analyses = list(self.analyses)
        if self._hud_last_t is not None and self.state == "playing":
            dt = now - self._hud_last_t
            if dt > 0:
                for i, item in enumerate(self.inputs):
                    hud = self.pipeline.get_by_name(f"hud{i}")
                    if hud is None:
                        continue
                    fps = (frames[i] - self._hud_last_frames[i]) / dt
                    if item["detector"] is not None:
                        text = f"{fps:.1f} fps · int={self.interval}"
                    else:
                        text = f"{fps:.1f} fps"
                    hud.set_property("text", text)
        self._hud_last_t = now
        self._hud_last_frames = frames
        self._hud_last_analyses = analyses
        return True

    def stop(self):
        self.exit.set()
        GLib.idle_add(self._stop)

    def _stop(self):
        if self.state != "error":
            self.state = "stopped"
        if self.pipeline is not None:
            self.pipeline.set_state(Gst.State.NULL)
        self.loop.quit()
        return False

    def on_message(self, bus, msg):
        if msg.type == Gst.MessageType.ELEMENT:
            body = msg.get_structure()          # one pandora-detections message per analyzed frame
            if body is not None and body.get_name() == "pandora-detections":
                index = body.get_uint("stream")[1]
                self.analyses[index] += 1
                self.objects[index] = body.get_uint("count")[1]
        elif msg.type == Gst.MessageType.ERROR:
            self.error = self.describe_error(msg)
            self.state = "error"
            GLib.idle_add(self._stop)
        elif (msg.type == Gst.MessageType.STATE_CHANGED and msg.src is self.pipeline
              and msg.parse_state_changed()[1] == Gst.State.PLAYING):
            self.state = "playing"

    def describe_error(self, msg):
        err, _ = msg.parse_error()
        name = msg.src.get_name() if msg.src else "pipeline"
        for k, d in enumerate(self.detectors):
            if name in (f"pre{k}", f"inf{k}", f"post{k}"):
                name = f"{d['name']} {d['precision']}"
        note = " (the board decodes at most 16 streams at a time)" if "Codec2" in err.message else ""
        return f"{name}: {err.message}{note}"

    def run(self, rtsp_port):
        Gst.init(None)
        server = GstRtspServer.RTSPServer()
        server.set_service(str(rtsp_port))
        self.outputs = {name: Output(server, name) for name in OUTPUTS}
        if server.attach(None) == 0:
            self.state, self.error = "error", f"RTSP port {rtsp_port} is in use"
            return
        self.pipeline = Gst.parse_launch(self.pipeline_text)
        for i, item in enumerate(self.inputs):
            loc = item["path"] if item["kind"] == "file" else item["url"]
            self.pipeline.get_by_name(f"src{i}").set_property("location", loc)
        self.sel = self.pipeline.get_by_name("sel")
        for name, output in self.outputs.items():
            self.pipeline.get_by_name(name).connect("new-sample", output.on_sample)
        for i in range(self.n):
            self.pipeline.get_by_name(f"t{i}").get_static_pad("sink").add_probe(Gst.PadProbeType.BUFFER, self.on_stream(i))
        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self.on_message)
        if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            message = bus.pop_filtered(Gst.MessageType.ERROR)
            self.state, self.error = "error", self.describe_error(message) if message else "The pipeline cannot start"
            self.pipeline.set_state(Gst.State.NULL)
            return
        GLib.timeout_add_seconds(1, self._update_hud)
        self.loop.run()

    def stats(self, system):
        outputs = {name: {"frames": o.frames, "bytes": o.bytes, "clients": len(o.sources)}
                   for name, o in self.outputs.items()}
        return dict(system, state=self.state, error=self.error, grid=self.grid, zoom=self.zoom, interval=self.interval,
                    streams=[{"name": item["name"], "objects": self.objects[i], "frames": self.frames[i],
                              "analyses": self.analyses[i], "detector": item["detector"]}
                             for i, item in enumerate(self.inputs)],
                    detectors=[{"name": d["name"], "precision": d["precision"]} for d in self.detectors],
                    outputs=outputs, overview_size=list(OVERVIEW),
                    pipeline=self.pipeline_text)


class System:
    """CPU load per core since the previous call, and memory, from /proc."""

    def __init__(self):
        self.last = self.read()

    @staticmethod
    def read():
        cores = []
        with open("/proc/stat") as f:
            for line in f:
                if line.startswith("cpu"):
                    v = [int(x) for x in line.split()[1:8]]
                    cores.append((sum(v), v[3] + v[4]))
        return cores

    def sample(self):
        now = self.read()
        loads = [round(100 * ((t1 - t0) - (i1 - i0)) / (t1 - t0)) if t1 > t0 else 0
                 for (t0, i0), (t1, i1) in zip(self.last, now)]
        self.last = now
        mem = {}
        with open("/proc/meminfo") as f:
            for line in f:
                key, value = line.split(":", 1)
                mem[key] = int(value.split()[0]) * 1024
        rss = 0
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    rss = int(line.split()[1]) * 1024
        return {"cpu": loads[0], "cores": loads[1:], "memory": {
            "total": mem["MemTotal"], "used": mem["MemTotal"] - mem["MemAvailable"], "worker": rss}}


def serve(worker, port):
    system = System()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, data, code=200):
            body = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if urlparse(self.path).path == "/stats":
                return self._json(worker.stats(system.sample()))
            return self._json({"error": "not found"}, 404)

        def do_POST(self):
            url = urlparse(self.path)
            if url.path == "/select":
                error = worker.select(int(parse_qs(url.query).get("i", ["0"])[0]))
                return self._json({"zoom": worker.zoom, "error": error}, 409 if error else 200)
            if url.path == "/interval":
                raw = parse_qs(url.query).get("value", [""])[0]
                try:
                    val = int(raw)
                except ValueError:
                    return self._json({"error": "Invalid interval"}, 400)
                error = worker.set_interval(val)
                return self._json({"interval": worker.interval, "error": error}, 409 if error else 200)
            if url.path == "/stop":
                worker.stop()
                return self._json({"state": "stopping"})
            return self._json({"error": "not found"}, 404)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def exit_with_server(worker):
    """End when the Web server goes away: its end of our standard input closes even if it was killed."""
    while os.read(0, 4096):
        pass
    worker.stop()
    time.sleep(5)            # normally the pipeline has ended by now; never keep the RTSP port
    os._exit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--port", type=int, help="control port on 127.0.0.1")
    parser.add_argument("--rtsp-port", type=int, default=8554)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--probe", nargs=2, metavar=("FILE", "OUT"))
    args = parser.parse_args()
    if args.probe:
        print(json.dumps(probe(*args.probe)))
        return
    # 16 hardware decoders plus two encoders and the RTSP server exceed the default 1024 soft FD limit (~1086 FDs).
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    target = 65536 if hard == resource.RLIM_INFINITY else min(65536, hard)
    if soft < target:
        resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))
    worker = Worker(json.loads(args.config.read_text()))
    serve(worker, args.port)
    threading.Thread(target=exit_with_server, args=(worker,), daemon=True).start()
    worker.run(args.rtsp_port)
    # After an error, keep answering /stats so the page can show it, until the server sends /stop.
    worker.exit.wait(600 if worker.state == "error" else 1)
    sys.exit(1 if worker.state == "error" else 0)


if __name__ == "__main__":
    main()
