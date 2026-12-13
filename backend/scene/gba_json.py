"""Incremental decoding of the two top-level GBA JSON layouts."""

import json
from pathlib import Path

MAX_RECORD_CHARS = 16 * 1024 * 1024


class JsonStream:
    """Retain one unfinished value between chunks, independent of line breaks."""

    def __init__(self, handle, chunk_size):
        self.handle = handle
        self.chunk_size = chunk_size
        self.buffer = ""
        self.offset = 0
        self.decoder = json.JSONDecoder()

    def more(self):
        chunk = self.handle.read(self.chunk_size)
        if not chunk:
            return False
        self.buffer = self.buffer[self.offset:] + chunk
        self.offset = 0
        return True

    def peek(self):
        while True:
            while self.offset < len(self.buffer) and self.buffer[self.offset].isspace():
                self.offset += 1
            if self.offset < len(self.buffer):
                return self.buffer[self.offset]
            if not self.more():
                return ""

    def expect(self, token):
        if self.peek() != token:
            raise ValueError(f"Malformed JSON in {self.handle.name}, expected {token!r}")
        self.offset += 1

    def value(self):
        self.peek()
        while True:
            try:
                value, end = self.decoder.raw_decode(self.buffer, self.offset)
            except json.JSONDecodeError as exc:
                if len(self.buffer) - self.offset > MAX_RECORD_CHARS or not self.more():
                    raise ValueError(f"Invalid, truncated or oversized record in {self.handle.name}") from exc
                continue
            if end == len(self.buffer) and isinstance(value, (float, int)) and self.more():
                continue
            self.offset = end
            return value

    def items(self, start, end):
        self.expect(start)
        first = True
        while self.peek() != end:
            if not first:
                self.expect(",")
            first = False
            yield self.value()
        self.expect(end)


def records(path: Path, *, geojson: bool, chunk_size: int = 1024 * 1024):
    with path.open(encoding="utf-8-sig") as handle:
        stream = JsonStream(handle, chunk_size)
        found = False
        kind = None
        for key in stream.items("{", "}"):
            if not isinstance(key, str):
                raise ValueError(f"Expected JSON object key in {path}")
            stream.expect(":")
            if geojson and key == "features":
                found = True
                for feature in stream.items("[", "]"):
                    if not isinstance(feature, dict) or feature.get("type") != "Feature":
                        raise ValueError(f"Invalid feature in {path}")
                    yield key, feature
            else:
                value = stream.value()
                if not geojson:
                    if not isinstance(value, dict) or "height" not in value:
                        raise ValueError(f"Invalid LoD1 height record in {path}")
                    yield key, value
                elif key == "type":
                    kind = value
                elif key == "crs" and value is not None:
                    props = value.get("properties") if isinstance(value, dict) else None
                    name = props.get("name") if isinstance(props, dict) else None
                    if not isinstance(name, str) or not name.endswith("3857"):
                        raise ValueError(f"Expected EPSG:3857 polygons in {path}")
        if stream.peek() or (geojson and (kind != "FeatureCollection" or not found)):
            raise ValueError(f"Invalid dataset structure in {path}")
