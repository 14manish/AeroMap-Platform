"""Unified object storage adapter supporting local filesystem and S3 / MinIO (via boto3)."""
import os
from pathlib import Path

import config


def _project_key(project_id: int, category: str, filename: str) -> str:
    clean = Path(filename).name
    return f"projects/{int(project_id)}/{category.strip('/')}/{clean}"


class LocalStorageBackend:
    name = "local"

    def __init__(self, root: Path | None = None):
        self.root = Path(root or config.STORAGE_ROOT)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        base = self.root.resolve()
        target = (base / key).resolve()
        if target != base and base not in target.parents:
            raise ValueError("Invalid storage key (path traversal blocked).")
        return target

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return key

    def get_bytes(self, key: str) -> bytes:
        p = self._path(key)
        if not p.is_file():
            raise FileNotFoundError(f"Storage object not found: {key}")
        return p.read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def usage_bytes(self, prefix: str = "") -> int:
        base = self._path(prefix) if prefix else self.root
        if not base.exists():
            return 0
        return sum(f.stat().st_size for f in base.rglob("*") if f.is_file())

    def put_file(self, key: str, src_path: Path, content_type: str = "application/octet-stream") -> str:
        return self.put_bytes(key, Path(src_path).read_bytes(), content_type=content_type)

    def ensure_bucket(self) -> dict:
        self.root.mkdir(parents=True, exist_ok=True)
        return {"backend": "local", "ok": True}

    def health(self) -> dict:
        return {"backend": "local", "ok": self.root.exists(), "root": str(self.root)}


class S3StorageBackend:
    """MinIO / AWS S3 compatible object storage adapter (uses boto3)."""
    name = "s3"

    def __init__(
        self,
        bucket: str,
        endpoint_url: str | None = None,
        access_key: str | None = None,
        secret_key: str | None = None,
        region: str = "us-east-1",
    ):
        import boto3
        self.bucket = bucket
        self.endpoint_url = endpoint_url
        self.client = boto3.client(
            "s3",
            endpoint_url=endpoint_url or None,
            aws_access_key_id=access_key or None,
            aws_secret_access_key=secret_key or None,
            region_name=region,
        )

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)
        return key

    def get_bytes(self, key: str) -> bytes:
        resp = self.client.get_object(Bucket=self.bucket, Key=key)
        return resp["Body"].read()

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def usage_bytes(self, prefix: str = "") -> int:
        total = 0
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            for obj in page.get("Contents") or []:
                total += int(obj.get("Size", 0))
        return total

    def put_file(self, key: str, src_path: Path, content_type: str = "application/octet-stream") -> str:
        self.client.upload_file(
            str(src_path),
            self.bucket,
            key,
            ExtraArgs={"ContentType": content_type},
        )
        return key

    def ensure_bucket(self) -> dict:
        try:
            self.client.head_bucket(Bucket=self.bucket)
            return {"backend": "s3", "ok": True, "bucket": self.bucket, "created": False}
        except Exception:
            self.client.create_bucket(Bucket=self.bucket)
            return {"backend": "s3", "ok": True, "bucket": self.bucket, "created": True}

    def health(self) -> dict:
        try:
            self.client.head_bucket(Bucket=self.bucket)
            return {"backend": "s3", "ok": True, "bucket": self.bucket, "endpoint": self.endpoint_url}
        except Exception as exc:
            return {"backend": "s3", "ok": False, "bucket": self.bucket, "error": str(exc)}


def get_storage_backend():
    backend = os.environ.get("STORAGE_BACKEND", "local").strip().lower()
    if backend in ("s3", "minio"):
        bucket = os.environ.get("S3_BUCKET", "aeromap")
        return S3StorageBackend(
            bucket=bucket,
            endpoint_url=os.environ.get("S3_ENDPOINT_URL"),
            access_key=os.environ.get("S3_ACCESS_KEY"),
            secret_key=os.environ.get("S3_SECRET_KEY"),
            region=os.environ.get("S3_REGION", "us-east-1"),
        )
    return LocalStorageBackend()


__all__ = ["LocalStorageBackend", "S3StorageBackend", "get_storage_backend", "_project_key"]
