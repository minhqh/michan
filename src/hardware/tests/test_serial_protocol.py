import pytest

from firmware.serial_protocol import (
    LineFramer,
    ProtocolError,
    crc8_ccitt,
    decode_frame,
    encode_frame,
)


def test_crc8_known_vector():
    assert crc8_ccitt(b"123456789") == 0xF4


def test_encode_uses_compact_json_uppercase_crc_and_newline():
    raw = encode_frame({"t": "tel", "seq": 1})
    body, crc = raw.rstrip(b"\n").split(b"*")
    assert body == b'{"t":"tel","seq":1}'
    assert len(crc) == 2
    assert crc == ("%02X" % crc8_ccitt(body)).encode("ascii")
    assert raw.endswith(b"\n")


def test_roundtrip_unicode_payload():
    payload = {"t": "ovl", "reasons": ["Cửa mở", "SECURITY"], "seq": 7}
    frame = decode_frame(encode_frame(payload))
    assert frame == payload


def test_missing_crc_is_rejected_in_strict_mode():
    assert decode_frame(b'{"t":"tel","seq":1}\n') is None


def test_corrupted_crc_is_rejected():
    raw = encode_frame({"t": "tel", "seq": 2})
    body, crc = raw.rstrip(b"\n").split(b"*")
    bad_crc = b"00" if crc != b"00" else b"01"
    assert decode_frame(body + b"*" + bad_crc + b"\n") is None


def test_malformed_or_non_object_json_returns_none():
    assert decode_frame(b"not-json*00\n") is None
    payload = encode_frame({"t": "tel"})
    assert decode_frame(payload.replace(b'{"t":"tel"}', b"[1,2,3]")) is None
    assert decode_frame(b"") is None
    assert decode_frame(b"\r\n") is None


def test_strict_crc_false_accepts_plain_json_and_frames_with_crc():
    assert decode_frame(b'{"t":"tel","seq":3}\n', strict_crc=False) == {
        "t": "tel",
        "seq": 3,
    }
    payload = {"t": "tel", "seq": 4}
    assert decode_frame(encode_frame(payload), strict_crc=False) == payload


def test_nan_is_not_encodable():
    with pytest.raises(ValueError):
        encode_frame({"t": "tel", "value": float("nan")})


def test_line_framer_handles_partial_and_multiple_lines():
    framer = LineFramer()
    assert framer.feed(b'{"a":1}*') == []
    assert framer.feed(b'00\n{"b":2}*00\n') == [b'{"a":1}*00', b'{"b":2}*00']
    assert framer.framing_errors == 0


def test_line_framer_discards_oversized_buffer():
    framer = LineFramer(max_line_bytes=16)
    assert framer.feed(b"x" * 32) == []
    assert framer.framing_errors == 1
    framer.reset()
    assert framer.feed(b"ok\n") == [b"ok"]

    assert framer.feed(b"y" * 32 + b"\n") == []
    assert framer.framing_errors == 2
    assert framer.feed(b"ok\n") == [b"ok"]
