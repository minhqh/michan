"""Internal deployer commands. Bootstrap credentials use the existing hidden input."""
import argparse
import getpass
import sys
import warnings
from collections.abc import Sequence

from pydantic import ValidationError
from pydantic_settings import SettingsError
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from .common.clock import SystemClock
from .common.config import Settings
from .common.db import (
    DataIntegrityError,
    StorageUnavailable,
    create_database_engine,
    session_factory,
)
from .common.errors import Problem
from .identity.service import IdentityService


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    engine: Engine | None = None
) -> int:
    """Run bootstrap or provisioning and return a process exit status."""
    parser = argparse.ArgumentParser(prog="michan-backend")
    parser.add_argument("command", choices=["bootstrap-admin", "provision-dashboard"])
    # Do not echo unrecognized argv, which may contain a pasted credential.
    args = list(sys.argv[1:] if argv is None else argv)
    if args in (["--help"], ["-h"]):
        parser.print_help()
        return 0

    provision = len(args) == 3 and args[:2] == ["provision-dashboard", "--file"]
    if args != ["bootstrap-admin"] and not provision:
        print(
            "Usage: python -m michan_backend.cli bootstrap-admin | "
            "provision-dashboard --file MANIFEST",
            file=sys.stderr
        )
        return 2

    owns_engine = engine is None
    try:
        settings = settings if settings is not None else Settings()
        if provision:
            from pathlib import Path

            from .dashboard.canonical import strict_json
            from .dashboard.service import DashboardService
            try:
                value = strict_json(Path(args[2]).read_bytes())
            except (OSError, UnicodeError):
                raise ValueError("Invalid manifest file") from None

            engine = engine if engine is not None else create_database_engine(settings)
            result = DashboardService(
                session_factory(engine),
                SystemClock(),
                settings
            ).provision(value)
            print(result)

            return 1 if result == "CATALOG_CONFLICT" else 0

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
        print(
            "VALIDATION_ERROR" if provision else
            "Invalid configuration or credential input.",
            file=sys.stderr
        )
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
        print(
            "A hidden password prompt is unavailable; "
            "use private environment injection.",
            file=sys.stderr
        )
        return 1
    except Exception:  # noqa: BLE001 - Keep unexpected bootstrap errors and credentials off stderr.
        print("Bootstrap failed.", file=sys.stderr)
        return 1
    finally:
        if owns_engine and engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
