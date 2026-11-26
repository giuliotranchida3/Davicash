import os

import pytest
from alembic import command
from alembic.config import Config

from davicash.core.db import dispose_engine


@pytest.fixture(scope="session", autouse=True)
def migrated_db() -> None:
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option(
        "script_location", os.path.join(os.path.dirname(__file__), "..", "migrations")
    )
    command.upgrade(cfg, "head")


@pytest.fixture(autouse=True)
async def _dispose():
    yield
    await dispose_engine()
