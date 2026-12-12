from sqlalchemy import inspect

from app.database import Base, engine


def ensure_schema() -> None:
    tables = set(inspect(engine).get_table_names())
    if tables and "plaza_checkouts" not in tables:
        raise RuntimeError("Use an empty PostgreSQL database dedicated to Plaza.")
    Base.metadata.create_all(bind=engine)
