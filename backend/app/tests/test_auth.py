from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.auth import (
    create_token,
    decode_token,
    hash_password,
    role_at_least,
    verify_password,
)
from app.config import DEFAULT_JWT_SECRET, Settings, assert_production_ready

NOW = datetime.now(UTC)
S = Settings(jwt_secret="a" * 40)


def test_hash_y_verificacion():
    h = hash_password("clave-muy-larga-1")
    assert h.startswith("scrypt$") and "clave-muy-larga-1" not in h
    assert verify_password("clave-muy-larga-1", h)
    assert not verify_password("otra", h)
    assert hash_password("x" * 12) != hash_password("x" * 12)  # sal distinta


@pytest.mark.parametrize("stored", ["", "basura", "bcrypt$1$2$3$4$5", "scrypt$x$y$z$a$b"])
def test_hash_malformado_no_valida_ni_lanza(stored):
    assert verify_password("x", stored) is False


def test_token_ida_y_vuelta_y_rechazos():
    t = create_token("ana", "approver", S, NOW)
    assert decode_token(t, S)["sub"] == "ana"
    with pytest.raises(jwt.InvalidTokenError):
        decode_token(t, Settings(jwt_secret="b" * 40))               # otra clave
    with pytest.raises(jwt.InvalidTokenError):
        decode_token(t[:-3] + "AAA", S)                              # firma alterada
    with pytest.raises(jwt.InvalidTokenError):
        decode_token(create_token("ana", "admin", S, NOW - timedelta(hours=3)), S)  # vencido
    none_tok = jwt.encode({"sub": "ana", "iss": "soat-ec", "iat": NOW,
                           "exp": NOW + timedelta(hours=1)}, None, algorithm="none")
    with pytest.raises(jwt.InvalidTokenError):
        decode_token(none_tok, S)                                    # alg=none


def test_jerarquia_de_roles():
    assert role_at_least("admin", "approver") and role_at_least("approver", "approver")
    assert not role_at_least("operator", "approver") and not role_at_least("viewer", "operator")
    assert not role_at_least("inventado", "viewer")


def test_produccion_exige_secretos_propios():
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        assert_production_ready(Settings(env="prod", jwt_secret=DEFAULT_JWT_SECRET))
    with pytest.raises(RuntimeError, match="CAP_SENDER"):
        assert_production_ready(Settings(env="prod", jwt_secret="a" * 40))
    assert_production_ready(Settings(env="prod", jwt_secret="a" * 40,
                                     cap_sender="alertas@mi-comunidad.org"))
    assert_production_ready(Settings(env="dev"))  # en dev no se exige
