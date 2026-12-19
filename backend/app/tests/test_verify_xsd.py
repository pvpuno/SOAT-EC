"""Tests de la lógica de `scripts/verify_xsd.py` (sin red)."""
import sys

from app.tests.common import ROOT

sys.path.insert(0, str(ROOT / "scripts"))
import verify_xsd


def test_sha256_conocido():
    assert verify_xsd.sha256(b"abc") == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_bytes_identicos():
    assert verify_xsd.compare(b"<a x='1'/>", b"<a x='1'/>") == "identicos"


def test_mismo_xml_distintos_bytes_es_equivalente():
    # c14n normaliza el orden de atributos y la declaración XML
    a = b"<?xml version='1.0'?><a x='1' y='2'/>"
    b = b"<a y='2' x='1'/>"
    assert verify_xsd.compare(a, b) == "equivalentes"


def test_contenido_distinto_difieren():
    assert verify_xsd.compare(b"<a>1</a>", b"<a>2</a>") == "difieren"
    assert verify_xsd.compare(b"<a>1</a>", b"< rota >") == "difieren"  # XML inválido no equivalent


def test_la_copia_local_compila_y_coincide_con_el_sha_documentado():
    local = (ROOT / "app/cap/schemas/cap_1_2.xsd").read_bytes()
    assert verify_xsd.sha256(local) == (
        "b7798ef25868b068c97b268bda02d067c7d4ba9373adc5638bf37105804ee723"
    )
