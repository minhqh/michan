import hashlib
import importlib

import pytest


def security():
    return importlib.import_module("michan_backend.identity.security")


@pytest.mark.parametrize(("raw", "expected"), [
    ("  MINH ", "minh"), ("Straße", "strasse"), ("MÌNH", "mình"),
    ("Ａ", "ａ"), ("x", "x"), ("ß"*64, "ss"*64),
])
def test_normalization(raw, expected):
    assert security().normalize_username(raw) == expected


@pytest.mark.parametrize("raw", ["", " ", "x"*65, "A\x00B", "A\x7fB", "A\x85B"])
def test_invalid_username(raw):
    with pytest.raises(ValueError):
        security().normalize_username(raw)


@pytest.mark.parametrize("password", [" "*8, "é"*128, "x"*8, " mật khẩu ", "😀"*8])
def test_password_is_preserved_including_unicode_and_spaces(password):
    module = security()
    assert module.validate_password(password) == password
    hashed = module.hash_password(password)
    assert hashed.startswith("$argon2id$")
    assert module.verify_password(password, hashed)
    assert not module.verify_password(password + "x", hashed)
    if password != password.strip():
        assert not module.verify_password(password.strip(), hashed)


@pytest.mark.parametrize("password", ["x"*7, "x"*129, b"abcdefgh", None])
def test_invalid_password(password):
    with pytest.raises(ValueError):
        security().validate_password(password)


def test_tokens_are_random_and_digest_is_sha256():
    module = security()
    tokens = {module.new_token() for _ in range(100)}
    assert len(tokens) == 100
    for token in tokens:
        assert len(token) >= 40
        assert module.token_digest(token) == hashlib.sha256(token.encode()).hexdigest()
        assert token != module.token_digest(token)

def test_password_does_not_normalize_unicode():
    module = security()
    composed = "é"*8
    decomposed = "e\u0301"*8
    hashed = module.hash_password(composed)
    assert module.verify_password(composed, hashed)
    assert not module.verify_password(decomposed, hashed)


def test_normalization_collisions_and_accent_distinction():
    module = security()
    assert module.normalize_username(" Straße ") == module.normalize_username("STRASSE")
    assert module.normalize_username("Mình") != module.normalize_username("Minh")
    assert module.normalize_username("Ａ") != module.normalize_username("A")
