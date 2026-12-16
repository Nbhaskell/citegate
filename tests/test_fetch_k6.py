import pytest

from tools.fetch_k6 import PINNED_SHA256, asset_name


@pytest.mark.parametrize(
    ("system", "machine", "expected"),
    [
        ("Windows", "AMD64", "k6-v2.4.0-windows-amd64.zip"),
        ("Linux", "x86_64", "k6-v2.4.0-linux-amd64.tar.gz"),
        ("Linux", "aarch64", "k6-v2.4.0-linux-arm64.tar.gz"),
        ("Darwin", "arm64", "k6-v2.4.0-macos-arm64.zip"),
    ],
)
def test_asset_name_matches_the_release_and_is_pinned(
    system: str, machine: str, expected: str
) -> None:
    assert asset_name(system, machine) == expected
    assert len(PINNED_SHA256[expected]) == 64


def test_an_unpinned_platform_is_refused() -> None:
    with pytest.raises(ValueError, match="pinned"):
        asset_name("Windows", "ARM64")
