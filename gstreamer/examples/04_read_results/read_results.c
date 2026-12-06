/* 04 Read the boxes of pandorayolov5 in your own C code.
 *
 * Builds the pipeline of 01 without the encoder (hardware-decoded NV12 straight into pandorayolov5
 * for the fused NV12 NEON fast path, without videoconvert to RGB), and reads the boxes attached to every frame
 * (GstVideoRegionOfInterestMeta with an ObjectDetection parameter) in a pad probe. Put your own logic where
 * the boxes are printed.
 *   adds to basics 10:  pandorayolov5 in the pipeline, and the label, confidence and box of each region
 *   build:  gstreamer/examples/04_read_results/build.sh
 *   usage:  gstreamer/examples/04_read_results/read_results [INPUT.mp4=samples/videos/pedestrian_area.mp4]
 *           (without INPUT, samples/videos/pedestrian_area.mp4 is made as in 01)
 *   env:    MODEL, PRECISION, CLASS_ID (as in 01)
 *   you should see, once a second:  frame 30: 10 persons
 *                                     person 73% at 1032,508 38x94
 */
#include <gst/gst.h>
#include <gst/video/video.h>
#include <glib-unix.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static GMainLoop *loop;
static GstElement *pipeline;
static guint64 frames;
static const char *what = "persons";

/* Runs on the streaming thread for every frame; keep it short. */
static GstPadProbeReturn on_frame(GstPad *pad, GstPadProbeInfo *info, gpointer data) {
    GstBuffer *buffer = GST_PAD_PROBE_INFO_BUFFER(info);
    gpointer state = NULL;
    GstMeta *meta;
    guint count = 0;
    (void)pad; (void)data;
    if (++frames % 30) return GST_PAD_PROBE_OK;
    while ((meta = gst_buffer_iterate_meta_filtered(buffer, &state, GST_VIDEO_REGION_OF_INTEREST_META_API_TYPE))) ++count;
    printf("frame %" G_GUINT64_FORMAT ": %u %s\n", frames, count, what);
    state = NULL;
    while ((meta = gst_buffer_iterate_meta_filtered(buffer, &state, GST_VIDEO_REGION_OF_INTEREST_META_API_TYPE))) {
        GstVideoRegionOfInterestMeta *roi = (GstVideoRegionOfInterestMeta *)meta;
        GstStructure *detection = gst_video_region_of_interest_meta_get_param(roi, "ObjectDetection");
        gdouble confidence = 0;
        if (detection) gst_structure_get_double(detection, "confidence", &confidence);
        printf("  %s %.0f%% at %u,%u %ux%u\n", g_quark_to_string(roi->roi_type), confidence, roi->x, roi->y, roi->w, roi->h);
    }
    return GST_PAD_PROBE_OK;
}

static gboolean on_message(GstBus *bus, GstMessage *message, gpointer data) {
    (void)bus; (void)data;
    if (GST_MESSAGE_TYPE(message) == GST_MESSAGE_ERROR) {
        GError *error = NULL;
        gst_message_parse_error(message, &error, NULL);
        fprintf(stderr, "error: %s\n", error->message);
        g_clear_error(&error);
        g_main_loop_quit(loop);
    } else if (GST_MESSAGE_TYPE(message) == GST_MESSAGE_EOS) {
        printf("end of stream after %" G_GUINT64_FORMAT " frames\n", frames);
        g_main_loop_quit(loop);
    }
    return TRUE;
}

static gboolean on_interrupt(gpointer data) {  /* Ctrl-C: end the stream cleanly */
    (void)data;
    gst_element_send_event(pipeline, gst_event_new_eos());
    return TRUE;
}

/* Runs a shell command and returns its standard output; used for the board profile and the sample video. */
static gchar *shell(const gchar *command) {
    gchar *out = NULL;
    gint status = 0;
    gchar *argv[] = {"bash", "-c", (gchar *)command, NULL};
    if (!g_spawn_sync(NULL, argv, NULL, G_SPAWN_SEARCH_PATH, NULL, NULL, &out, NULL, &status, NULL) || status != 0) {
        fprintf(stderr, "failed: %s\n", command);
        exit(1);
    }
    return out;
}

int main(int argc, char **argv) {
    gst_init(&argc, &argv);
    GstElementFactory *factory = gst_element_factory_find("pandorayolov5");
    if (!factory) {
        fprintf(stderr, "pandorayolov5 cannot be loaded; run first: source gstreamer/setup_env.sh\n");
        return 1;
    }
    gst_object_unref(factory);
    gchar *here = g_path_get_dirname(argv[0]);
    gchar *examples = g_build_filename(here, "..", NULL);
    const char *source = argc > 1 ? argv[1] : "samples/videos/pedestrian_area.mp4";
    if (argc < 2) {
        gchar *cmd = g_strdup_printf("'%s/_street_sample.sh' '%s'", examples, source);
        g_free(shell(cmd));
        g_free(cmd);
    }
    /* The decoder name and caps come from basics/profile.sh, the one place the board's element names live. */
    gchar *cmd = g_strdup_printf(". '%s/../basics/profile.sh'; printf '%%s ! %%s' \"$H264_DEC\" \"$HW_CAPS\"", examples);
    gchar *decoder = shell(cmd);
    g_free(cmd);
    gchar *default_model = g_build_filename(examples, "..", "..", "models", "yolov5s", NULL);
    const char *model = getenv("MODEL") ? getenv("MODEL") : default_model;
    const char *class_id = getenv("CLASS_ID") ? getenv("CLASS_ID") : "0";
    const char *precision = getenv("PRECISION") && *getenv("PRECISION") ? getenv("PRECISION") : "w8a8";
    if (strcmp(class_id, "0") != 0) what = "objects";

    gchar *description = g_strdup_printf(
        "filesrc location=\"%s\" ! qtdemux ! h264parse ! %s ! pandorayolov5 model=\"%s\" precision=%s class-id=%s ! fakesink name=sink",
        source, decoder, model, precision, class_id);
    GError *error = NULL;
    pipeline = gst_parse_launch(description, &error);
    if (!pipeline || error) {
        fprintf(stderr, "cannot build the pipeline: %s\n", error ? error->message : "unknown error");
        return 1;
    }
    GstElement *sink = gst_bin_get_by_name(GST_BIN(pipeline), "sink");
    GstPad *pad = gst_element_get_static_pad(sink, "sink");
    gst_pad_add_probe(pad, GST_PAD_PROBE_TYPE_BUFFER, on_frame, NULL, NULL);
    gst_object_unref(pad);
    gst_object_unref(sink);

    loop = g_main_loop_new(NULL, FALSE);
    GstBus *bus = gst_element_get_bus(pipeline);
    gst_bus_add_watch(bus, on_message, NULL);
    g_unix_signal_add(SIGINT, on_interrupt, NULL);
    if (gst_element_set_state(pipeline, GST_STATE_PLAYING) == GST_STATE_CHANGE_FAILURE) {
        GstMessage *message = gst_bus_pop_filtered(bus, GST_MESSAGE_ERROR);
        if (message) gst_message_parse_error(message, &error, NULL);
        fprintf(stderr, "%s\n", error ? error->message : "the pipeline cannot start; run with GST_DEBUG=3 for details");
        gst_element_set_state(pipeline, GST_STATE_NULL);
        return 1;
    }
    gst_object_unref(bus);
    g_main_loop_run(loop);
    gst_element_set_state(pipeline, GST_STATE_NULL);
    gst_object_unref(pipeline);
    g_free(description);
    g_free(decoder);
    g_free(default_model);
    g_free(examples);
    g_free(here);
    return 0;
}
