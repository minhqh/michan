"""Alembic environment using caller-owned connections or a configured owned engine."""

from alembic import context
from sqlalchemy.engine import Connection

from michan_backend.alerts import models as alert_models  # noqa: F401
from michan_backend.automation import models as automation_models  # noqa: F401
from michan_backend.common.config import Settings
from michan_backend.common.db import Base, create_database_engine
from michan_backend.dashboard import (
    models as dashboard_models,  # noqa: F401 - Register dashboard tables in Base.metadata.
)
from michan_backend.identity import (
    models as identity_models,  # noqa: F401 - Register identity tables in Base.metadata.
)
from michan_backend.recommender import models as recommender_models  # noqa: F401
from michan_backend.system_settings import (
    models as settings_models,  # noqa: F401 - Register settings tables in Base.metadata.
)
from michan_backend.voice import models as voice_models  # noqa: F401

config = context.config
target_metadata = Base.metadata


def run(connection: Connection) -> None:
    """Run pending Alembic revisions within the supplied connection's migration transaction."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    settings = Settings()
    context.configure(
        url=settings.database_url.get_secret_value(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()

elif config.attributes.get("connection") is not None:
    run(config.attributes["connection"])

else:
    engine = create_database_engine(Settings())
    try:
        with engine.connect() as connection:
            run(connection)
    finally:
        engine.dispose()
