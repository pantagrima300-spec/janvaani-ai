from alembic import context

from app.core.config import get_settings
from app.core.db import Base, make_engine
import app.models  # noqa: F401  (register models)

target_metadata = Base.metadata
_s = get_settings()
url = _s.migration_database_url or _s.database_url  # schema changes run as the owner role, never as the app role


def run_migrations_online() -> None:
    engine = make_engine(url)
    with engine.connect() as conn:
        context.configure(connection=conn, target_metadata=target_metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    run_migrations_online()
