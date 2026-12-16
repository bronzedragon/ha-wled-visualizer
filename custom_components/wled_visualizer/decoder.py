"""Exact-resolution WLED Peek decoding, independent of Home Assistant."""
from dataclasses import dataclass
import json
import re

_HEX = re.compile(r"[0-9a-fA-F]{6}\Z")


@dataclass(frozen=True, slots=True)
class Geometry:
    width: int
    height: int = 1
    matrix: bool = False

    def __post_init__(self):
        if any(type(v) is not int or v < 1 for v in (self.width, self.height)):
            raise ValueError("Invalid dimensions")
        if self.count > 16384 or (not self.matrix and self.height != 1):
            raise ValueError("Unsupported geometry")
        if self.matrix and max(self.width, self.height) > 255:
            raise ValueError("Matrix dimensions exceed binary header")

    @property
    def count(self):
        return self.width * self.height


@dataclass(frozen=True, slots=True)
class Frame:
    geometry: Geometry
    pixels: tuple[str, ...]

    def segment(self, start: int, stop: int) -> tuple[str, ...]:
        """Slice controller-order pixels; not a physical layout mapping."""
        if self.geometry.matrix:
            raise ValueError("1D slicing is not supported for matrix geometry")
        if type(start) is not int or type(stop) is not int or not 0 <= start < stop <= len(self.pixels):
            raise ValueError("Invalid segment boundaries")
        return self.pixels[start:stop]


def decode_frame(raw: bytes | str, geometry: Geometry) -> Frame | None:
    """Reject malformed, sampled, or mismatched frames rather than guessing."""
    if isinstance(raw, bytes):
        header = bytes((76, 2, geometry.width, geometry.height)) if geometry.matrix else b"L\x01"
        if not raw.startswith(header) or len(raw) != len(header) + 3 * geometry.count:
            return None
        data = raw[len(header):]
        return Frame(geometry, tuple(data[i:i+3].hex() for i in range(0, len(data), 3)))
    if not isinstance(raw, str):
        return None
    try:
        obj = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(obj, dict) or type(obj.get('n', 1)) is not int or obj.get('n', 1) != 1:
        return None
    pixels = obj.get('leds')
    if not isinstance(pixels, list) or len(pixels) != geometry.count:
        return None
    if not all(isinstance(p, str) and _HEX.fullmatch(p) for p in pixels):
        return None
    # Legacy JSON is only accepted as full-length, controller-order pixels.
    return Frame(geometry, tuple(p.lower() for p in pixels))
