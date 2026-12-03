"""Pure crop geometry and image validation; no external services."""

from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from PIL import Image
from pydantic import ValidationError

from app.collages import Box, SplitIn, crop_image, jpeg, read_image


@pytest.mark.parametrize(
    "extra",
    [
        {"x": -0.1},
        {"x": 0.8},
        {"height": 0},
        {"width": float("nan")},
        {"colour": "unknown"},
        {"y": 0.9},
    ],
)
def test_invalid_boxes_are_rejected(extra):
    with pytest.raises(ValidationError):
        Box.model_validate(
            {"x": 0, "y": 0, "width": 0.5, "height": 0.5, "colour": "red"} | extra
        )


def test_four_panels_crop_to_correct_pixels():
    image = Image.new("RGB", (400, 400))
    colours = ["red", "blue", "green", "yellow"]
    for i, colour in enumerate(colours):
        x, y = (i % 2) * 200, (i // 2) * 200
        image.paste(colour, (x, y, x + 200, y + 200))
        crop = crop_image(
            image, Box(x=x / 400, y=y / 400, width=0.5, height=0.5, colour=colour)
        )
        assert crop.size == (200, 200)
        assert crop.getpixel((100, 100)) == Image.new("RGB", (1, 1), colour).getpixel(
            (0, 0)
        )
        with Image.open(BytesIO(jpeg(crop, 100, 80))) as thumb:
            assert thumb.size == (100, 100)


def test_split_requires_one_to_sixteen_boxes():
    b = {"x": 0, "y": 0, "width": 1, "height": 1, "colour": "red"}
    for boxes in ([], [b] * 17):
        with pytest.raises(ValidationError):
            SplitIn(upload_id=1, thumb_upload_id=2, boxes=boxes)


def test_invalid_image_and_wrong_size_rejected(monkeypatch):
    import app.collages as module

    class Bucket:
        def get_object(self, **kwargs):
            return {"Body": BytesIO(b"not a jpeg")}

    monkeypatch.setattr(module, "get_s3", lambda: Bucket())
    for size, status in ((10, 422), (9, 409)):
        with pytest.raises(HTTPException) as exc:
            read_image(SimpleNamespace(object_key="test.jpg", bytes=size))
        assert exc.value.status_code == status
