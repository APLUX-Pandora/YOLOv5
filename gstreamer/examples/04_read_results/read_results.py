#!/usr/bin/python3
"""04 Read the boxes of pandorayolov5 in your own Python code.

Builds the pipeline of 01 without the encoder (hardware-decoded NV12 straight into pandorayolov5
for the fused NV12 NEON fast path, without videoconvert to RGB), and reads the boxes attached to every frame
(GstVideoRegionOfInterestMeta with an ObjectDetection parameter) in a pad probe. Put your own logic where
the boxes are printed.
  adds to basics 10:  pandorayolov5 in the pipeline, and the label, confidence and box of each region
  usage:  /usr/bin/python3 gstreamer/examples/04_read_results/read_results.py [INPUT.mp4=samples/videos/pedestrian_area.mp4]
          (the system Python, which has the GStreamer bindings python3-gi; without INPUT, samples/videos/pedestrian_area.mp4 is made as in 01)
  env:    MODEL, PRECISION, CLASS_ID (as in 01)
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
    while True:  # pandorayolov5 numbers the boxes on each frame 0, 1, 2, ...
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
    if Gst.ElementFactory.find("pandorayolov5") is None:
        sys.exit("pandorayolov5 cannot be loaded; run first: source gstreamer/setup_env.sh")
    source = sys.argv[1] if len(sys.argv) > 1 else "samples/videos/pedestrian_area.mp4"
    if len(sys.argv) < 2:
        subprocess.run([str(EXAMPLES / "_street_sample.sh"), source], check=True)
    model = os.environ.get("MODEL", str(EXAMPLES.parents[1] / "models" / "yolov5s"))
    precision = os.environ.get("PRECISION") or "w8a8"
    decoder, caps = board_profile()
    pipeline = Gst.parse_launch(
        f'filesrc location="{source}" ! qtdemux ! h264parse ! {decoder} ! {caps} '
        f'! pandorayolov5 model="{model}" precision={precision} class-id={os.environ.get("CLASS_ID", "0")} ! fakesink name=sink')

    counter = [0]
    pipeline.get_by_name("sink").get_static_pad("sink").add_probe(Gst.PadProbeType.BUFFER, on_frame, counter)
    loop = GLib.MainLoop()

    def on_message(bus, message):
        if message.type == Gst.MessageType.ERROR:
            error, debug = message.parse_error()
            print(f"error: {error.message}", file=sys.stderr)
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


if __name__ == "__main__":
    main()
