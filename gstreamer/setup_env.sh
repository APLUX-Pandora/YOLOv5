# Source it: `source gstreamer/setup_env.sh` (from the Demo root, or by its path from anywhere).
# Makes pandorayolov5preproc, pandorayolov5infer, pandorayolov5post and pandoraoverlay in gstreamer/plugins loadable.
# They use the SDK library in sdk/lib and the Pandora Runtime library of the Runtime wheel installed in the Demo's
# environment (see Install): the active virtual environment, else the Demo's .venv. The Runtime library is never copied.
_pandora_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
if [ -n "${VIRTUAL_ENV:-}" ]; then _pandora_python="$VIRTUAL_ENV/bin/python"; else _pandora_python="$_pandora_root/.venv/bin/python"; fi
_pandora_runtime=$("$_pandora_python" -c "import pathlib, pandora_runtime; print(pathlib.Path(pandora_runtime.__file__).parent)" 2> /dev/null)
if [ -z "$_pandora_runtime" ]; then
  echo "cannot find the Pandora Runtime: install the Demo first (README, Install) and activate its environment"
else
  export LD_LIBRARY_PATH="$_pandora_runtime${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  export GST_PLUGIN_PATH="$_pandora_root/gstreamer/plugins${GST_PLUGIN_PATH:+:$GST_PLUGIN_PATH}"
  gst-inspect-1.0 pandorayolov5preproc > /dev/null 2>&1 && gst-inspect-1.0 pandorayolov5infer > /dev/null 2>&1 \
    && gst-inspect-1.0 pandorayolov5post > /dev/null 2>&1 && gst-inspect-1.0 pandoraoverlay > /dev/null 2>&1 \
    && echo "pandorayolov5preproc, pandorayolov5infer, pandorayolov5post and pandoraoverlay are ready" \
    || echo "cannot load the elements; run: gst-inspect-1.0 pandorayolov5infer"
fi
unset _pandora_root _pandora_python _pandora_runtime
