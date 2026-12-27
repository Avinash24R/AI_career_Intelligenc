import pytest

from app.agents.candidate import load_profile
from app.gateway import Gateway
from app.store import Store
from tests.fakes import FakeSession, settings


@pytest.fixture
def profile():
    return load_profile("data/profile.json")


@pytest.fixture
def make_gateway(tmp_path):
    def build(script=None, **extra):
        cfg = settings(tmp_path, **extra)
        session, sleeps = FakeSession(script), []
        gateway = Gateway(cfg, Store(tmp_path), session=session, sleep=sleeps.append)
        return gateway, session, sleeps

    return build
