"""Draws detections on a copy of the image (shared by the examples)."""
from PIL import Image, ImageDraw

_COLORS = [(46, 204, 113), (52, 152, 219), (231, 76, 60), (241, 196, 15), (155, 89, 182), (26, 188, 156)]


def draw(image_path, detections, output_path):
    with Image.open(image_path) as source:
        image = source.convert("RGB")
    canvas = ImageDraw.Draw(image)
    width = max(2, round(max(image.size) / 400))
    for box, label, score, class_id in zip(detections.boxes, detections.labels, detections.scores, detections.class_ids):
        color = _COLORS[int(class_id) % len(_COLORS)]
        x1, y1, x2, y2 = (float(v) for v in box)
        canvas.rectangle((x1, y1, x2, y2), outline=color, width=width)
        canvas.text((x1 + width, max(0.0, y1 - 12)), f"{label} {score:.2f}", fill=color)
    image.save(output_path)
