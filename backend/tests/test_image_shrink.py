"""送 VLM 前的图片分辨率自适应：大图缩放、小图原样、异常输入不炸。"""
from __future__ import annotations

import io

from PIL import Image

from app.adapters.llm import MAX_IMAGE_SIDE, _shrink_image


def _png(w: int, h: int, color: str = "white") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, format="PNG")
    return buf.getvalue()


class TestShrinkImage:
    def test_large_image_downscaled(self):
        data = _png(2400, 1600)
        out, mime = _shrink_image(data, "image/png")
        with Image.open(io.BytesIO(out)) as im:
            assert max(im.size) <= MAX_IMAGE_SIDE
            assert im.size == (1024, 683)  # 等比
        assert mime == "image/jpeg"  # 缩放后转 JPEG 省体积

    def test_small_image_untouched(self):
        data = _png(400, 300)
        out, mime = _shrink_image(data, "image/png")
        assert out == data and mime == "image/png"

    def test_boundary_size_untouched(self):
        data = _png(MAX_IMAGE_SIDE, MAX_IMAGE_SIDE)
        out, mime = _shrink_image(data, "image/png")
        assert out == data and mime == "image/png"

    def test_garbage_bytes_pass_through(self):
        out, mime = _shrink_image(b"not an image at all", "image/png")
        assert out == b"not an image at all" and mime == "image/png"

    def test_custom_max_side(self):
        data = _png(800, 600)
        out, mime = _shrink_image(data, "image/png", max_side=200)
        with Image.open(io.BytesIO(out)) as im:
            assert max(im.size) == 200
