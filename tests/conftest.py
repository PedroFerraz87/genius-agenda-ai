import os

# Precisa vir antes de importar a aplicação, para os testes não tocarem no banco real.
os.environ["DATABASE_URL"] = "sqlite:///./test_genius_agenda.db"
os.environ["IMAGE_PROVIDER"] = "none"  # testes nunca chamam a API de imagens
os.environ["REMINDERS_ENABLED"] = "false"  # o worker é testado direto, sem thread

import pytest

from app.db.models import Base
from app.db.session import SessionLocal, engine


@pytest.fixture
def session():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db_session:
        yield db_session
