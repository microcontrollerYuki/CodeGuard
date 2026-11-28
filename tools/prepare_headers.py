"""Install the matching LLVM 18 builtin C headers for source runs and Windows builds."""

import hashlib
import io
import tarfile
from pathlib import Path
from urllib.request import urlopen


PACKAGE = (
    "https://apt.llvm.org/bookworm/pool/main/l/llvm-toolchain-18/"
    "libclang-common-18-dev_18.1.8~++20240731024826+3b5b5c1ec4a3-1~exp1~20240731144843.145_amd64.deb"
)
DIGEST = "bac3411e6f08c827d5898b24bc0ef366071ed408651648fc569382ffa16a8eec"
ROOT = Path(__file__).resolve().parents[1] / "codeguard" / "resources" / "clang"


def install_headers(package: bytes) -> None:
    if hashlib.sha256(package).hexdigest() != DIGEST:
        raise ValueError("Downloaded LLVM package has an unexpected SHA-256 checksum.")
    # Debian packages are ar archives. Only extract headers and the copyright notice.
    offset = 8
    while offset < len(package):
        header = package[offset:offset + 60]
        size = int(header[48:58])
        start = offset + 60
        if header[:16].strip() == b"data.tar.xz":
            break
        offset = start + size + size % 2
    else:
        raise ValueError("LLVM package contains no data.tar.xz")

    prefix = "./usr/lib/llvm-18/lib/clang/18/"
    with tarfile.open(fileobj=io.BytesIO(package[start:start + size]), mode="r:xz") as archive:
        for member in archive:
            if not member.isfile():
                continue
            if member.name.startswith(prefix + "include/"):
                dest = ROOT / member.name.removeprefix(prefix)
            elif member.name == "./usr/share/doc/libclang-common-18-dev/copyright":
                dest = ROOT / "COPYRIGHT.txt"
            else:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(archive.extractfile(member).read())
    print(f"LLVM builtin headers ready in {ROOT}")


if __name__ == "__main__":
    with urlopen(PACKAGE, timeout=60) as response:
        install_headers(response.read())
