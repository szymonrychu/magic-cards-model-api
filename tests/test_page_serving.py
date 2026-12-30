"""The served page: the `MCM_WEB_DIST` setting, missing files, and the test user."""

from __future__ import annotations

import asyncio
from contextlib import nullcontext
from pathlib import Path

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from magic_cards_model_api import oidc, page_serving


@pytest.mark.parametrize("prefix", ["/", "/" + "0" * 32 + "/"])
def test_a_missing_file_is_a_404_not_the_page(client: TestClient, prefix: str) -> None:
    for name in ("gone.js", "assets/gone"):
        assert client.get(prefix + name).status_code == 404, name


def test_the_history_pages_answer_the_page(client: TestClient) -> None:
    page = client.get("/").text
    for path in ("/history", "/history/statistics"):
        assert client.get(path).text == page, path


def test_web_dist_is_the_default_and_must_be_built(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="not built"):
        page_serving.page_dir({}, tmp_path)
    other = tmp_path / "elsewhere"
    assert page_serving.chosen_dir({"MCM_WEB_DIST": str(other)}, tmp_path) == other
    built = tmp_path / "web" / "dist"
    built.mkdir(parents=True)
    (built / "index.html").write_text('<meta name="build-id" content="abc">')
    assert page_serving.page_dir({}, tmp_path) == built
    assert page_serving.build_id(built) == "abc"
    assert "immutable" in page_serving.cache_control(built / "assets" / "a-1.js", built)
    for name in ("index.html", "sw.js"):
        assert page_serving.cache_control(built / name, built) == "no-cache"


def test_the_test_user_is_refused_beside_a_login() -> None:
    with pytest.raises(RuntimeError):
        oidc.validate_test_user({"MCM_TEST_USER": "t", "OIDC_ISSUER": "https://x"})


def test_the_test_user_is_every_anonymous_caller(monkeypatch: pytest.MonkeyPatch) -> None:
    request = Request({"type": "http", "headers": []})
    assert oidc.current_user(request) is None
    monkeypatch.setenv("MCM_TEST_USER", "lan-test")
    user = oidc.current_user(request)
    assert user is not None and user.sub == "lan-test"


def test_only_a_starting_server_needs_the_built_page(tmp_path: Path) -> None:
    assert page_serving.chosen_dir({}, tmp_path) == tmp_path / "web" / "dist"

    async def start() -> None:
        async with page_serving.lifespan(nullcontext, {}, tmp_path)(None):
            pass

    with pytest.raises(RuntimeError, match="not built"):
        asyncio.run(start())
