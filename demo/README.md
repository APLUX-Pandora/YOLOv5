# Web Demo

Follow [Install](../README.md#1-install) and [Get the model](../README.md#2-get-the-model). For the **Video streams** tab, also download the sample videos from the Demo root:

```bash
hf download APLUX-Pandora/YOLOv5 --local-dir . --include "samples/videos/*"
```

From the Demo root, in the activated environment:

```bash
bash demo/run.sh --port 51120
```

The Demo offers every model folder in `models/` (`--models` selects another folder) and starts with YOLOv5s in its default precision; `--model` and `--precision` start with another one.

Open `http://<device-ip>:51120`, replacing `<device-ip>` with the IP address of the device running the Demo.

## Single image

Pick a sample image or upload a JPEG, PNG or WebP photo (up to 16 megapixels), then click **Detect**. The page draws the boxes with labels and scores and shows the native NPU inference time measured on the device. **Model** and **Precision** list what is downloaded for this device; choosing another one loads it onto the NPU while the page shows that it is initializing, and the previous model is released. A model that cannot be loaded leaves the current one in place. **Persons only** keeps the `person` class, for models that have one; the slider sets the score threshold. Picking a sample only fills the input; nothing runs until you click **Detect**.

## Video streams

Up to 16 videos run through one GStreamer pipeline on the device: hardware decoders, one `pandorayolov5` for each model and precision in use, `pandoraoverlay` drawing the boxes, and two hardware H.264 encoders. The result leaves the device as two RTSP streams, as it would in a real deployment; watch them in VLC (Media → Open Network Stream) or with `ffplay -rtsp_transport tcp <address>`:

| Address | Content |
| --- | --- |
| `rtsp://<device-ip>:8554/overview` | All streams in one grid sized to the number of inputs, 1920×1080, about 8 Mbit/s |
| `rtsp://<device-ip>:8554/zoom` | The stream chosen on the page, at its own resolution, about 6 Mbit/s |

- **Inputs**: the page opens with the 16 inputs filled with the sample videos. Each input can instead be an uploaded H.264 mp4 (up to 1920×1080 and 64 MB; it loops) or a stream address: `rtsp://host/path`, or `rtmp://host/app/stream` (RTMP needs both the application and the stream name).
- **Model of each stream**: every input has its own model list with the models and precisions in `models/`, and **No detection** to pass a stream through. **All streams** sets all of them. The default is YOLOv5s w8a8 when it is downloaded, else the model the Demo started with. Streams with the same model share it. Press **Stop** to change models.
- **Analysis FPS** sets the target analysis rate (`Full`, `15`, `10`, `5`, or `1`; default `Full`, corresponding to `analysis-fps=120` for full-rate inference). It can be chosen before starting and switched live while running without restarting the session or interrupting streams.
- **Start** loads the models onto the NPU, runs the pipeline and shows both addresses. The **Streams** panel shows each stream's model, decoded frame rate and analyses per second; click a stream to show it on `/zoom`, and open players switch without reconnecting. Each stream also overlays its live decoded and analysis frame rates in the top-right corner, visible on both `/overview` and `/zoom`. The zoom switches between streams of the same picture size as input 1; a stream of another size is refused with a message. A stream that stops sending frames is marked *no signal*.
- The page shows the decoded frames per second of all streams, the average analyses per second of the analyzed streams, the inferences per second, the objects, both outputs' frame rate, bit rate and players, and the device CPU (per core) and memory over the last 60 seconds. **Pipeline running on the device** shows the pipeline, ready to adapt; the [GStreamer guide](../gstreamer/README.md) explains its parts.
- **Stop** ends the session. One session runs at a time; reopening the page shows the running session.

With the 16 sample videos on QCS8550, every stream is decoded at its full rate (24 or 25 fps), each stream is analyzed about 8 times per second with YOLOv5s w8a8 (every third frame), and the device CPU is about 40% busy. Heavier models update the boxes less often, while the video keeps its frame rate. **Persons only** applies to the models that have a `person` class.

The tab needs the GStreamer Python bindings of the system Python (`/usr/bin/python3` with `python3-gi`, preinstalled on the Aidlux image). `demo/video_worker.py` runs the pipeline and the RTSP server with it; `--system-python` selects another interpreter and `--rtsp-port` another RTSP port.

## Notes

The pages use the public `pandora_yolov5` API and the `pandorayolov5` element, like the examples. The page itself only receives numbers; video stays on the device and the RTSP streams. Single-image detection serves one request at a time; a request that arrives while another runs is rejected with a message. Uploaded videos stay in a temporary folder on the device until the Demo stops. `--host` defaults to `0.0.0.0` and `--port` to `51120`. No authentication or TLS is provided; use a trusted LAN. Stop the server with `Ctrl+C`.
