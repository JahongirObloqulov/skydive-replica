"""Tests for normalized 0..1000 coordinate mapping and JPEG frame encoding."""

from PIL import Image

from skydive.screen.capture import ScreenCapture, ScreenGeometry


def test_norm_to_px_and_roundtrip_with_monitor_offset() -> None:
    geom = ScreenGeometry(left=1920, top=100, width=2560, height=1440)
    assert geom.norm_to_px(0, 0) == (1920, 100)
    assert geom.norm_to_px(1000, 1000) == (1920 + 2559, 100 + 1439)

    px, py = geom.norm_to_px(500, 250)
    nx, ny = geom.px_to_norm(px, py)
    assert abs(nx - 500) <= 1
    assert abs(ny - 250) <= 1


def test_norm_to_px_clamps_out_of_bounds() -> None:
    geom = ScreenGeometry(left=0, top=0, width=1000, height=500)
    assert geom.norm_to_px(-50, 1500) == (0, 499)


def test_encode_frame_resizes_large_image() -> None:
    cap = ScreenCapture(max_dim=640, jpeg_quality=70)
    img = Image.new("RGB", (2560, 1440), color=(20, 40, 80))
    jpeg = cap.encode_frame(img)
    assert jpeg[:2] == b"\xff\xd8"  # Valid JPEG header

    import io

    decoded = Image.open(io.BytesIO(jpeg))
    assert max(decoded.size) == 640
    assert decoded.size == (640, 360)
