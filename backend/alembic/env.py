from sqlalchemy import create_engine, pool

from alembic import context
from app.config import get_settings
from app.db.models import Base

target_metadata = Base.metadata


def include_object(obj, name, type_, reflected, compare_to):
    # Ignorar tablas internas de PostGIS y particiones de readings
    is_internal = name == "spatial_ref_sys" or name.startswith("readings_")
    return not (type_ == "table" and is_internal)


def run_migrations_online() -> None:
    engine = create_engine(get_settings().database_url, poolclass=pool.NullPool)
    with engine.connect() as conn:
        context.configure(
            connection=conn, target_metadata=target_metadata, include_object=include_object
        )
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
