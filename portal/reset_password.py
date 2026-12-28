"""Give someone a new one-time password from the server, for example when the only factory manager is locked out.

    .venv\\Scripts\\python -m portal.reset_password <username>
"""
import sys

from portal import store


def main(argv: list[str]) -> int:
    con = store.connect()
    if len(argv) != 1 or not store.user(con, argv[0]):
        print("Usage: python -m portal.reset_password <username>")
        print("Logins:", ", ".join(u["username"] for u in store.users(con)) or "none yet")
        return 1
    pw = store.temporary_password()
    store.set_password(con, argv[0], pw, must_change=True)
    print(f"One-time password for {argv[0]}: {pw}\nThey choose their own password when they sign in.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
