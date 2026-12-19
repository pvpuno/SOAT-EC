from app.security import redact


def test_redacta_claves_pii():
    out = redact({"phone": "+593991234567", "device_token": "abc", "zone": "ESM-ESMER-01"})
    assert out["phone"] == "[REDACTED]" and out["device_token"] == "[REDACTED]"
    assert out["zone"] == "ESM-ESMER-01"


def test_redacta_telefonos_en_texto_y_anidados():
    out = redact({"msg": "llamar al +593 99 123 4567 ya", "items": [{"email": "a@b.c"}]})
    assert "123 4567" not in out["msg"]
    assert out["items"][0]["email"] == "[REDACTED]"


def test_no_muta_el_original():
    original = {"phone": "0991234567"}
    redact(original)
    assert original["phone"] == "0991234567"
