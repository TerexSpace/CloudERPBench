import os
from typing import Iterator

from sqlmodel import Session, create_engine


DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://erp:erp@db:5432/erp")
engine = create_engine(DATABASE_URL, echo=False)


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session
