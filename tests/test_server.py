"""The path guard keeps calls inside the API; test it without network."""

import pytest

from server import check_path


@pytest.mark.parametrize(
    "path",
    [
        "/me",
        "/me/organizations",
        "/organizations/abc/projects",
        "/organizations/abc/projects/def/deployments",
        "/organizations/abc/projects/def/deployments/ghi/logs",
        "/organizations/abc/projects/def/environments/prod/secrets",
        "/me/api-key",
    ],
)
def test_api_paths_allowed(path: str) -> None:
    """Paths under /me and /organizations pass through unchanged."""
    assert check_path(path) == path


@pytest.mark.parametrize(
    "path",
    [
        "/oauth/device/token",
        "/organizations/../me",
        "https://example.com/organizations",
        "organizations",
    ],
)
def test_outside_paths_blocked(path: str) -> None:
    """Paths outside the API are refused."""
    with pytest.raises(ValueError, match=r"Only|stay inside"):
        check_path(path)
