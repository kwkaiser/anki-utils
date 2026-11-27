import hashlib
from pathlib import Path


def partial_md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as f:
        for i in range(-1, 11):
            f.seek((1024 << ((2 * i) & 31)) & 0xFFFFFFFF)
            sample = f.read(1024)
            if not sample:
                break
            digest.update(sample)
    return digest.hexdigest()
