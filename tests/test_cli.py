from typing import Any

import pytest

from doneproof_mcp import cli


class FakeServer:
    transport: str | None = None

    def run(self, *, transport: str) -> None:
        self.transport = transport


def test_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeServer()

    def factory(**kwargs: Any) -> FakeServer:
        assert kwargs == {"host": "127.0.0.1", "port": 9002}
        return fake

    monkeypatch.setattr(cli, "create_server", factory)
    cli.main(["--port", "9002"])
    assert fake.transport == "stdio"
    with pytest.raises(SystemExit, match="port"):
        cli.main(["--port", "0"])


def test_cli_public_bind(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SystemExit, match="ALLOW_NETWORK_BIND"):
        cli.main(["--transport", "streamable-http", "--host", "0.0.0.0"])
    monkeypatch.setenv("DONEPROOF_ALLOW_NETWORK_BIND", "1")
    fake = FakeServer()
    monkeypatch.setattr(cli, "create_server", lambda **_: fake)
    cli.main(["--transport", "streamable-http", "--host", "0.0.0.0"])
    assert fake.transport == "streamable-http"
