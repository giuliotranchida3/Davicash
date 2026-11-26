"""Genera l'hash argon2 della password della dashboard: python -m davicash.core.hashpw"""

import getpass

from argon2 import PasswordHasher

if __name__ == "__main__":
    pw = getpass.getpass("Password dashboard: ")
    if len(pw) < 12:
        raise SystemExit("usa almeno 12 caratteri")
    print(PasswordHasher().hash(pw))
