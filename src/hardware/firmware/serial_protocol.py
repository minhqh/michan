"""Newline-delimited JSON framing with CRC-8-CCITT for the Yolo:Bit UART.

Wire format (UTF-8)::

    <JSON_COMPACT>*<CRC8_HEX_2_CHARS>\n

CRC-8-CCITT parameters used by every Mi-chan component:

* polynomial ``0x07``
* initial value ``0x00``
* no input reflection, no output reflection
* final XOR ``0x00``

The module is dependency free (it runs unchanged on MicroPython and CPython).
"""

import json

CRC8_POLY = 0x07
FRAME_SEPARATOR = "*"
LINE_TERMINATOR = "\n"


class ProtocolError(ValueError):
    """Raised when a frame can not be decoded safely."""


def crc8_ccitt(data):
    """Return the CRC-8/ATM (CCITT, poly 0x07) checksum of ``data``."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    crc = 0x00
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ CRC8_POLY) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc


def encode_frame(payload, with_crc=True):
    """Encode ``payload`` (dict) into a single UART line (bytes).

    ``with_crc=False`` keeps the bare JSON form which is only intended for
    local debugging (``strict_crc=False`` on the receiving side).
    """
    if not isinstance(payload, dict):
        raise ProtocolError("frame payload must be a JSON object")
    try:
        text = json.dumps(
            payload,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except TypeError:  # MicroPython's json.dumps has a narrower signature.
        text = json.dumps(payload)
    body = text.encode("utf-8")
    if with_crc:
        return body + b"*" + ("%02X" % crc8_ccitt(body)).encode("ascii") + b"\n"
    return body + b"\n"


def decode_frame(line, strict_crc=True):
    """Decode one UART line into a dict.

    Returns ``None`` for blank/garbage lines, CRC mismatches, malformed JSON or
    non-object payloads.  This function never raises for untrusted input so a
    noisy serial link can not crash the reader thread.
    """
    if line is None:
        return None
    if isinstance(line, (bytes, bytearray)) and len(line) > 16388:
        return None
    if isinstance(line, (bytes, bytearray)):
        try:
            text = bytes(line).decode("utf-8")
        except UnicodeDecodeError:
            return None
    else:
        text = str(line)
    text = text.rstrip("\r\n")
    if not text.strip():
        return None

    body = text
    if strict_crc:
        marker = text.rfind(FRAME_SEPARATOR)
        if marker <= 0:
            return None
        body = text[:marker]
        supplied = text[marker + 1 :].strip()
        if len(supplied) != 2:
            return None
        try:
            expected = int(supplied, 16)
        except ValueError:
            return None
        try:
            body_bytes = body.encode("utf-8")
        except UnicodeEncodeError:
            return None
        if crc8_ccitt(body_bytes) != expected:
            return None
    elif text.rfind(FRAME_SEPARATOR) > 0:
        # Tolerate frames that still carry a CRC while strict mode is off.
        candidate = decode_frame(text, strict_crc=True)
        if candidate is not None:
            return candidate
        body = text[: text.rfind(FRAME_SEPARATOR)]

    try:
        payload = json.loads(body)
    except (ValueError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    return payload


class LineFramer:
    """Incremental byte -> line splitter with a hard upper bound.

    The UART may deliver partial lines or several lines in a single read.
    Oversized lines are discarded instead of growing memory without bound.
    """

    def __init__(self, max_line_bytes=16384):
        self._buffer = bytearray()
        self._max = int(max_line_bytes)
        self.framing_errors = 0

    def feed(self, data):
        if isinstance(data, str):
            data = data.encode("utf-8")
        if not data:
            return []
        self._buffer.extend(data)
        lines = []
        while True:
            index = self._buffer.find(b"\n")
            if index < 0:
                break
            if index > self._max:
                del self._buffer[: index + 1]
                self.framing_errors += 1
                continue
            raw = bytes(self._buffer[:index])
            del self._buffer[: index + 1]
            if raw:
                lines.append(raw)
            else:
                self.framing_errors += 1
        if len(self._buffer) > self._max:
            self._buffer.clear()
            self.framing_errors += 1
        return lines

    def reset(self):
        self._buffer.clear()


# Alias for the CRC helper; the canonical name documents the algorithm.
crc8 = crc8_ccitt
