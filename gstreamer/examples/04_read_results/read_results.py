#!/usr/bin/python3
"""04 Read the boxes of pandorayolov5preproc/infer/post in your own Python code.

Builds the straight-line three-element serial pipeline of 01 without the encoder (hardware-decoded NV12 GBM
straight into pandorayolov5preproc for Adreno EGL zero-copy preprocessing, without videoconvert to RGB),
and reads the boxes attached to every frame (GstVideoRegionOfInterestMeta with an ObjectDetection parameter)
in a pad probe. Put your own logic where the boxes are printed.
  adds to basics 10:  pandorayolov5preproc -> pandorayolov5infer -> pandorayolov5post in the pipeline
  usage:  /usr/bin/python3 gstreamer/examples/04_read_results/read_results.py [INPUT.mp4=samples/videos/pedestrian_area.mp4]
          (the system Python, which has the GStreamer bindings python3-gi)
  env:    MODEL, PRECISION, CLASS_ID, INTERVAL, BACKEND (as in 01)
  you should see, once a second:  frame 30: 10 persons
                                    person 73% at 1032,508 38x94
"""
import os
import pathlib
import subprocess
import sys

try:
    import gi
    gi.require_version("Gst", "1.0")
    gi.require_version("GstVideo", "1.0")
    from gi.repository import GLib, Gst, GstVideo
except (ImportError, ValueError):
    sys.exit("needs the GStreamer Python bindings: run with /usr/bin/python3 (package python3-gi)")

HERE = pathlib.Path(__file__).resolve().parent
EXAMPLES = HERE.parent


def board_profile():
    """Decoder name and caps from basics/profile.sh, the one place the board's element names live."""
    out = subprocess.run(["bash", "-c", '. "$1"; printf "%s\\n%s" "$H264_DEC" "$HW_CAPS"', "_",
                          str(EXAMPLES.parent / "basics/profile.sh")], capture_output=True, text=True, check=True)
    return out.stdout.split("\n")


def on_frame(pad, info, counter):
    """Runs on the streaming thread for every frame; keep it short."""
    counter[0] += 1
    if counter[0] % 30:
        return Gst.PadProbeReturn.OK
    buffer = info.get_buffer()
    boxes = []
    while True:  # pandorayolov5post numbers the boxes on each frame 0, 1, 2, ...
        roi = GstVideo.buffer_get_video_region_of_interest_meta_id(buffer, len(boxes))
        if roi is None:
            break
        detection = roi.get_param("ObjectDetection")
        confidence = detection.get_double("confidence")[1] if detection else 0.0
        boxes.append((GLib.quark_to_string(roi.roi_type), confidence, roi.x, roi.y, roi.w, roi.h))
    what = "persons" if os.environ.get("CLASS_ID", "0") == "0" else "objects"
    print(f"frame {counter[0]}: {len(boxes)} {what}")
    for label, confidence, x, y, w, h in boxes:
        print(f"  {label} {confidence:.0f}% at {x},{y} {w}x{h}")
    return Gst.PadProbeReturn.OK


def main():
    Gst.init(None)
    for elem in ("pandorayolov5preproc", "pandorayolov5infer", "pandorayolov5post"):
        if Gst.ElementFactory.find(elem) is None:
            sys.exit(f"{elem} cannot be loaded; run first: source gstreamer/setup_env.sh")
    source = sys.argv[1] if len(sys.argv) > 1 else "samples/videos/pedestrian_area.mp4"
    if not os.path.isfile(source):
        sys.exit(f"input video not found: {source}")
    model = os.environ.get("MODEL", str(EXAMPLES.parents[1] / "models" / "yolov5s"))
    precision = os.environ.get("PRECISION") or "w8a8"
    class_id = os.environ.get("CLASS_ID", "0")
    interval = os.environ.get("INTERVAL", "0")
    backend = os.environ.get("BACKEND", "auto")
    decoder, caps = board_profile()
    pipeline = Gst.parse_launch(
        f'filesrc location="{source}" ! qtdemux ! h264parse ! {decoder} ! {caps} '
        f'! queue ! pandorayolov5preproc backend={backend} interval={interval} '
        f'! queue ! pandorayolov5infer model="{model}" precision={precision} '
        f'! queue ! pandorayolov5post class-id={class_id} ! fakesink name=sink')

    counter = [0]
    failed = [False]
    pipeline.get_by_name("sink").get_static_pad("sink").add_probe(Gst.PadProbeType.BUFFER, on_frame, counter)
    loop = GLib.MainLoop()

    def on_message(bus, message):
        if message.type == Gst.MessageType.ERROR:
            error, _ = message.parse_error()
            print(f"error: {error.message}", file=sys.stderr)
            failed[0] = True
            loop.quit()
        elif message.type == Gst.MessageType.EOS:
            print(f"end of stream after {counter[0]} frames")
            loop.quit()

    bus = pipeline.get_bus()
    bus.add_signal_watch()
    bus.connect("message", on_message)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, 2, lambda: pipeline.send_event(Gst.Event.new_eos()) or True)  # Ctrl-C
    if pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
        message = bus.pop_filtered(Gst.MessageType.ERROR)
        pipeline.set_state(Gst.State.NULL)
        sys.exit(message.parse_error()[0].message if message else "the pipeline cannot start; run with GST_DEBUG=3 for details")
    loop.run()
    pipeline.set_state(Gst.State.NULL)
    if failed[0]:
        sys.exit(1)


if __name__ == "__main__":
    main()
