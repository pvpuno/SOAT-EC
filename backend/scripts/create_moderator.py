"""Uso: python scripts/create_moderator.py <usuario> <viewer|operator|approver|admin>
La contraseña se pide por consola (o variable MODERATOR_PASSWORD). Mínimo 12 caracteres."""
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.auth import MIN_PASSWORD_LEN, ROLES, hash_password
from app.db.models import Moderator
from app.db.session import SessionLocal


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[2] not in ROLES:
        print(__doc__)
        return 2
    username, role = sys.argv[1], sys.argv[2]
    pw = os.environ.get("MODERATOR_PASSWORD") or getpass.getpass("Contraseña: ")
    if len(pw) < MIN_PASSWORD_LEN:
        print(f"La contraseña debe tener al menos {MIN_PASSWORD_LEN} caracteres.")
        return 2
    with SessionLocal() as s:
        s.add(Moderator(username=username, password_hash=hash_password(pw), role=role))
        s.commit()
    print(f"Moderador '{username}' ({role}) creado.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
