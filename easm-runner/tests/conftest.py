import pytest
from fastapi.testclient import TestClient

from runner.main import create_app
from runner.settings import Settings
from tests.support import TOKEN
from tests.support import make_settings
from tests.support import make_toolchain


@pytest.fixture
def settings(tmp_path) -> Settings:
    return make_settings(tmp_path)


@pytest.fixture
def make_client():
    clients = []

    def make(settings: Settings, *, version: str = "7.993", runners=None, authorized: bool = True) -> TestClient:
        app = create_app(settings, toolchain=make_toolchain(settings, version), runners=runners)
        client = TestClient(app)
        client.__enter__()
        clients.append(client)
        if authorized:
            client.headers["Authorization"] = f"Bearer {TOKEN}"
        return client

    yield make
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def client(make_client, settings) -> TestClient:
    return make_client(settings)
