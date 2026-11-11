"""Internal bootstrap only. No credentials accepted as command-line arguments."""
import argparse
import getpass
import sys
import warnings

from pydantic import ValidationError
from pydantic_settings import SettingsError
from sqlalchemy.exc import SQLAlchemyError

from .common.clock import SystemClock
from .common.config import Settings
from .common.db import create_database_engine, session_factory, DataIntegrityError, StorageUnavailable
from .common.errors import Problem
from .identity.service import IdentityService


def main(argv=None, *, settings=None, engine=None):
    parser = argparse.ArgumentParser(prog="michan-backend")
    parser.add_argument("command", choices=["bootstrap-admin"])
    # Do not echo unrecognized argv, which may contain a pasted credential.
    args = list(sys.argv[1:] if argv is None else argv)
    if args in (["--help"], ["-h"]):
        parser.print_help()
        return 0
    if args != ["bootstrap-admin"]:
        print("Usage: python -m michan_backend.cli bootstrap-admin", file=sys.stderr)
        return 2
    owns_engine = engine is None
    try:
        settings = settings if settings is not None else Settings()
        username = settings.bootstrap_admin_username
        if username is None:
            username = input("Initial Admin username: ")
        password = settings.bootstrap_admin_password
        if password is not None:
            raw_password = password.get_secret_value()
        else:
            with warnings.catch_warnings():
                # getpass may fall back to echoing stdin when no secure terminal
                # is available. Fail before that fallback can read a secret.
                warnings.simplefilter("error", getpass.GetPassWarning)
                raw_password = getpass.getpass("Initial Admin password: ")
        engine = engine if engine is not None else create_database_engine(settings)
        service = IdentityService(session_factory(engine), SystemClock(), settings)
        created = service.bootstrap_admin(username, raw_password)
        print("Admin created." if created else "Already initialized.")
        return 0
    except (ValidationError, SettingsError, ValueError):
        print("Invalid configuration or credential input.", file=sys.stderr)
        return 2
    except Problem as error:
        print(error.code, file=sys.stderr)
        return 1
    except DataIntegrityError:
        print("DATA_INTEGRITY_ERROR", file=sys.stderr)
        return 1
    except (StorageUnavailable, SQLAlchemyError):
        print("STORAGE_UNAVAILABLE", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("Bootstrap cancelled.", file=sys.stderr)
        return 1
    except getpass.GetPassWarning:
        print("A hidden password prompt is unavailable; use private environment injection.", file=sys.stderr)
        return 1
    except Exception:
        print("Bootstrap failed.", file=sys.stderr)
        return 1
    finally:
        if owns_engine and engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
