"""Icon/Logo: nur Dateien, die Home Assistant liest, in den Größen der Brand-Richtlinien."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

BRAND = Path(__file__).parents[1] / "custom_components" / "node64" / "brand"
ALLOWED = {
    "icon.png", "icon@2x.png", "dark_icon.png", "dark_icon@2x.png",
    "logo.png", "logo@2x.png", "dark_logo.png", "dark_logo@2x.png",
}


def test_only_allowed_files() -> None:
    files = {p.name for p in BRAND.iterdir()}
    assert files <= ALLOWED
    assert "icon.png" in files


def test_sizes_and_transparency() -> None:
    for path in BRAND.iterdir():
        with Image.open(path) as im:
            assert im.format == "PNG"
            assert im.mode == "RGBA", f"{path.name} braucht Transparenz"
            scale = 2 if "@2x" in path.name else 1
            if "icon" in path.name:
                assert im.size == (256 * scale, 256 * scale), path.name
            else:
                assert 128 * scale <= min(im.size) <= 256 * scale, path.name
            assert im.getbbox() is not None, f"{path.name} ist leer"
