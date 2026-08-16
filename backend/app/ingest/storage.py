import hashlib
import uuid
from pathlib import Path

from app.config import settings


def storage_root() -> Path:
    root = Path(settings.storage_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def save_blob(data: bytes, filename: str) -> tuple[str, str]:
    """Persist bytes under a content-addressed path. Returns (relative_path, sha256)."""
    digest = sha256_bytes(data)
    suffix = Path(filename).suffix.lower()
    # Shard by digest prefix so one directory does not accumulate every upload.
    relative = Path(digest[:2]) / f"{digest}{suffix}"
    target = storage_root() / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        tmp = target.with_suffix(target.suffix + f".{uuid.uuid4().hex}.tmp")
        tmp.write_bytes(data)
        tmp.replace(target)
    return str(relative), digest


def resolve(relative_path: str) -> Path:
    return storage_root() / relative_path


def delete_blob(relative_path: str) -> None:
    path = resolve(relative_path)
    if path.exists():
        path.unlink()
