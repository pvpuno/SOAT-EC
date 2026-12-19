"""Verifica la copia local del XSD CAP 1.2 contra la descarga directa de OASIS.

Uso: python scripts/verify_xsd.py [--url URL] [--local RUTA] [--offline]
Compara SHA-256; si los bytes difieren, compara el XML canonicalizado (c14n).
Sale 0 si son idénticos o equivalentes, 1 si difieren en contenido, 2 si la descarga falla.
"""
import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

from lxml import etree

OFFICIAL_URL = "http://docs.oasis-open.org/emergency/cap/v1.2/CAP-v1.2.xsd"
LOCAL = Path(__file__).parents[1] / "app" / "cap" / "schemas" / "cap_1_2.xsd"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(data: bytes) -> bytes:
    return etree.tostring(etree.fromstring(data), method="c14n")


def fetch(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "SOAT-EC-xsd-verify/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def compare(local: bytes, official: bytes) -> str:
    """'identicos' | 'equivalentes' (mismo XML, distinto byte a byte) | 'difieren'."""
    if local == official:
        return "identicos"
    try:
        if canonical(local) == canonical(official):
            return "equivalentes"
    except etree.XMLSyntaxError:
        pass
    return "difieren"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default=OFFICIAL_URL)
    ap.add_argument("--local", type=Path, default=LOCAL)
    ap.add_argument("--offline", action="store_true", help="no descargar; solo informar el SHA local")
    args = ap.parse_args()
    local = args.local.read_bytes()
    print(f"local:     {args.local}  sha256={sha256(local)}")
    if args.offline:
        return 0
    try:
        official = fetch(args.url)
    except Exception as exc:  # noqa: BLE001 - cualquier fallo de red/certificado = no verificable
        print(f"descarga fallida: {exc}", file=sys.stderr)
        return 2
    print(f"oficial:   {args.url}  sha256={sha256(official)}")
    result = compare(local, official)
    print(f"resultado: {result}")
    return 0 if result in ("identicos", "equivalentes") else 1


if __name__ == "__main__":
    sys.exit(main())
