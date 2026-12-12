"""The read-path guard is the security boundary; test it without network."""

import pytest

from server import check_read_path


@pytest.mark.parametrize(
    "path",
    [
        "/me",
        "/me/organizations",
        "/organizations/abc/projects",
        "/organizations/abc/projects/def/deployments",
        "/organizations/abc/projects/def/deployments/ghi/logs",
    ],
)
def test_read_paths_allowed(path: str) -> None:
    """Read paths under /me and /organizations pass through unchanged."""
    assert check_read_path(path) == path


@pytest.mark.parametrize(
    "path",
    [
        "/organizations/abc/projects/def/environments/prod/secrets",
        "/organizations/abc/projects/def/environments/prod/secrets/KEY/reveal",
        "/organizations/abc/service-accounts/def/api-keys",
        "/me/api-key",
        "/oauth/device/token",
        "/organizations/../me",
        "https://example.com/organizations",
        "organizations",
    ],
)
def test_sensitive_paths_blocked(path: str) -> None:
    """Secret, api-key and escaping paths are refused."""
    with pytest.raises(ValueError, match=r"not exposed|Only|stay inside"):
        check_read_path(path)
