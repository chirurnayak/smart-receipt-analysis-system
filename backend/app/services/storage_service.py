import hashlib
import os
from pathlib import Path

import httpx


BACKEND_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = BACKEND_DIR / "uploads" / ".cache"


def _supabase_config() -> tuple[str, str, str]:
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    bucket = os.getenv("SUPABASE_STORAGE_BUCKET", "receipts").strip() or "receipts"
    return url, key, bucket


def is_supabase_storage_enabled() -> bool:
    url, key, _ = _supabase_config()
    return bool(url and key)


def upload_receipt_bytes(
    object_key: str,
    content: bytes,
    content_type: str,
    local_dir: Path,
    local_filename: str,
) -> str:
    """Store receipt bytes in Supabase Storage when configured, else local disk."""
    url, key, bucket = _supabase_config()
    if url and key:
        endpoint = f"{url}/storage/v1/object/{bucket}/{object_key.lstrip('/')}"
        headers = {
            "Authorization": f"Bearer {key}",
            "apikey": key,
            "Content-Type": content_type or "application/octet-stream",
            "x-upsert": "true",
        }
        with httpx.Client(timeout=30.0) as client:
            response = client.post(endpoint, headers=headers, content=content)
            response.raise_for_status()
        return f"supabase://{bucket}/{object_key.lstrip('/')}"

    local_dir.mkdir(parents=True, exist_ok=True)
    local_path = local_dir / local_filename
    local_path.write_bytes(content)
    return str(local_path)


def materialize_stored_file(stored_path: str) -> Path:
    """Return a readable local Path, downloading from Supabase Storage into cache if needed."""
    if not stored_path.startswith("supabase://"):
        return Path(stored_path)

    url, key, _ = _supabase_config()
    without_scheme = stored_path[len("supabase://") :]
    bucket, _, object_key = without_scheme.partition("/")
    suffix = Path(object_key).suffix
    cache_name = f"{hashlib.sha256(stored_path.encode('utf-8')).hexdigest()}{suffix}"
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cached_path = CACHE_DIR / cache_name
    if cached_path.is_file() and cached_path.stat().st_size > 0:
        return cached_path

    endpoint = f"{url}/storage/v1/object/{bucket}/{object_key}"
    headers = {
        "Authorization": f"Bearer {key}",
        "apikey": key,
    }
    with httpx.Client(timeout=30.0) as client:
        response = client.get(endpoint, headers=headers)
        response.raise_for_status()
        cached_path.write_bytes(response.content)
    return cached_path


def delete_stored_file(stored_path: str) -> None:
    """Delete a stored receipt from Supabase Storage (and local cache) or local disk."""
    if not stored_path:
        return
    if stored_path.startswith("supabase://"):
        url, key, _ = _supabase_config()
        without_scheme = stored_path[len("supabase://") :]
        bucket, _, object_key = without_scheme.partition("/")
        suffix = Path(object_key).suffix
        cache_name = f"{hashlib.sha256(stored_path.encode('utf-8')).hexdigest()}{suffix}"
        cached_path = CACHE_DIR / cache_name
        if cached_path.is_file():
            cached_path.unlink(missing_ok=True)
        if url and key:
            endpoint = f"{url}/storage/v1/object/{bucket}/{object_key}"
            headers = {
                "Authorization": f"Bearer {key}",
                "apikey": key,
            }
            with httpx.Client(timeout=15.0) as client:
                client.delete(endpoint, headers=headers)
        return

    local_path = Path(stored_path)
    if local_path.is_file():
        local_path.unlink(missing_ok=True)
