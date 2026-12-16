"""Download the pinned k6 into .tools/k6/ (git-ignored) for the load tests (Phase 7).

  python -m tools.fetch_k6

k6 (AGPL-3.0) is a separate test program run from the command line; it is not a dependency of
CiteGate, not in the image and not linked (D-034). The download comes from the project's GitHub
release and is checked against the SHA-256 values pinned below (from the release's checksums
file). To change the version, update VERSION and the checksums.
"""

import platform
import urllib.request
from pathlib import Path

from tools.secret_scan import REPO_ROOT, extract_binary, verify_checksum

VERSION = "2.4.0"
RELEASE_URL = f"https://github.com/grafana/k6/releases/download/v{VERSION}/"
PINNED_SHA256 = {
    f"k6-v{VERSION}-{k}": v
    for k, v in {
        "linux-amd64.tar.gz": "5a5ecf23529ccf93135bc7e5b0c1cd5126ecf5f2672e22eed1556a0ab74abb87",
        "linux-arm64.tar.gz": "7bb415f59d81ad649a86f6da6b3e1bd2e4e64e84909deef13e9bca70608abccb",
        "macos-amd64.zip": "e4ab42bf4546fb13d54008dee1d018a37ff74f74536da27496c12cc1dfedfd59",
        "macos-arm64.zip": "5715745adf4e5ebc92965b26b7785e54e685a370466448cb587b383330a24f20",
        "windows-amd64.zip": "aaa90b3afc336faf90172c7addf45c4f41305f6f188e3d564f79466e80ac68e3",
    }.items()
}


def asset_name(system: str, machine: str) -> str:
    os_name = {"windows": "windows", "linux": "linux", "darwin": "macos"}.get(system.lower())
    arch = {"amd64": "amd64", "x86_64": "amd64", "arm64": "arm64", "aarch64": "arm64"}.get(
        machine.lower()
    )
    name = f"k6-v{VERSION}-{os_name}-{arch}.{'tar.gz' if os_name == 'linux' else 'zip'}"
    if name not in PINNED_SHA256:
        raise ValueError(f"No k6 build is pinned for this platform: {system} {machine}")
    return name


def binary_path(root: Path = REPO_ROOT, system: str = platform.system()) -> Path:
    return root / ".tools" / "k6" / ("k6.exe" if system.lower() == "windows" else "k6")


def fetch(root: Path = REPO_ROOT) -> Path:
    asset = asset_name(platform.system(), platform.machine())
    with urllib.request.urlopen(RELEASE_URL + asset, timeout=120) as response:
        data = response.read()
    verify_checksum(data, PINNED_SHA256[asset])
    target = binary_path(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(extract_binary(asset, data, "k6"))
    target.chmod(0o755)
    return target


if __name__ == "__main__":
    print(f"Installed k6 {VERSION} at {fetch()}")
