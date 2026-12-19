import pytest

from app.cap.severity_map import DB_TO_CAP, from_cap, to_cap


@pytest.mark.parametrize("db,cap", DB_TO_CAP.items())
def test_ida_y_vuelta(db, cap):
    assert to_cap(db) == cap and from_cap(cap) == db


def test_valores_invalidos():
    with pytest.raises(ValueError):
        to_cap("Severe")  # ya capitalizado: error explícito, no silencioso
    with pytest.raises(ValueError):
        from_cap("severe")
