"""Recovery: replace the app password with a random one and print it.

Run inside the backend container (see reset_password.sh / reset_password.bat at the repo root):
    docker exec -it back python /app/reset_password.py
"""

import logging
import secrets
import sys

from controllers import auth
from db import get_db
from db.models import utc_now

# token_urlsafe(n) gives about 1.3 * n characters.
PASSWORD_BYTES = 15
EXIT_FAILURE = 1

logger = logging.getLogger(__name__)


def generate_password() -> str:
    """
    Generate a random password, safe to type

    Returns:
        str: 20 URL-safe characters
    """
    return secrets.token_urlsafe(PASSWORD_BYTES)


def reset_password() -> int:
    """
    Force a new random password into the database and print it

    Returns:
        int: process exit code
    """
    password = generate_password()
    try:
        with get_db() as db:
            signed_out = auth.force_password(db, password, utc_now())
    except auth.AuthError as error:
        logger.error("%s", error)
        return EXIT_FAILURE
    print("AthenaCognis password reset.")
    print()
    print(f"    New password: {password}")
    print()
    print(f"{signed_out} device(s) signed out. Passkeys still work.")
    print(
        "Sign in with this password, then change it to your own one in "
        "Settings > Authentication > Change password."
    )
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    sys.exit(reset_password())
