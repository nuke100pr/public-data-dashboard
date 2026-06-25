"""Object storage abstraction: local disk (file://) or S3-compatible (s3://, MinIO or AWS).

Raw data is write-once: `put(..., overwrite=False)` refuses to replace an existing object.
"""
from __future__ import annotations

import os
from abc import ABC, abstractmethod
from pathlib import Path
from urllib.parse import urlparse

from .config import get_settings


class ObjectExistsError(FileExistsError):
    pass


class ObjectStore(ABC):
    base_uri: str

    @abstractmethod
    def put(self, key: str, data: bytes, overwrite: bool = False) -> str: ...

    @abstractmethod
    def get(self, key: str) -> bytes: ...

    @abstractmethod
    def exists(self, key: str) -> bool: ...

    @abstractmethod
    def list(self, prefix: str = "") -> list[str]: ...

    @abstractmethod
    def delete(self, key: str) -> None: ...

    def uri(self, key: str) -> str:
        return f"{self.base_uri.rstrip('/')}/{key.lstrip('/')}"

    def key_from_uri(self, uri: str) -> str:
        base = self.base_uri.rstrip("/") + "/"
        if not uri.startswith(base):
            raise ValueError(f"{uri} is not inside {self.base_uri}")
        return uri[len(base):]


class LocalStore(ObjectStore):
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.base_uri = f"file://{self.root.resolve()}"

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root.resolve() not in path.parents and path != self.root.resolve():
            raise ValueError(f"key escapes store root: {key}")
        return path

    def put(self, key: str, data: bytes, overwrite: bool = False) -> str:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not overwrite:
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            except FileExistsError as exc:
                raise ObjectExistsError(key) from exc
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
        else:
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(path)
        return self.uri(key)

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

    def list(self, prefix: str = "") -> list[str]:
        base = self.root.resolve()
        return sorted(str(p.relative_to(base)) for p in base.rglob("*")
                      if p.is_file() and str(p.relative_to(base)).startswith(prefix))

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


class S3Store(ObjectStore):
    def __init__(self, bucket: str, prefix: str = ""):
        import boto3  # local import: not needed for file:// stores

        settings = get_settings()
        self.bucket, self.prefix = bucket, prefix.strip("/")
        self.client = boto3.client("s3", endpoint_url=settings.s3_endpoint_url or None,
                                   region_name=settings.aws_region)
        self.base_uri = f"s3://{bucket}" + (f"/{self.prefix}" if self.prefix else "")

    def _key(self, key: str) -> str:
        return f"{self.prefix}/{key}" if self.prefix else key

    def put(self, key: str, data: bytes, overwrite: bool = False) -> str:
        kwargs = {} if overwrite else {"IfNoneMatch": "*"}   # conditional write: never replace raw objects
        try:
            self.client.put_object(Bucket=self.bucket, Key=self._key(key), Body=data, **kwargs)
        except self.client.exceptions.ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"PreconditionFailed", "412"}:
                raise ObjectExistsError(key) from exc
            raise
        return self.uri(key)

    def get(self, key: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=self._key(key))["Body"].read()

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=self._key(key))
            return True
        except self.client.exceptions.ClientError:
            return False

    def list(self, prefix: str = "") -> list[str]:
        keys: list[str] = []
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=self._key(prefix)):
            for obj in page.get("Contents", []):
                k = obj["Key"]
                keys.append(k[len(self.prefix) + 1:] if self.prefix else k)
        return sorted(keys)

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=self._key(key))


def store_from_uri(uri: str) -> ObjectStore:
    parsed = urlparse(uri)
    if parsed.scheme == "file":
        return LocalStore(parsed.path)
    if parsed.scheme == "s3":
        return S3Store(parsed.netloc, parsed.path)
    raise ValueError(f"unsupported store URI: {uri}")


def raw_store() -> ObjectStore:
    return store_from_uri(get_settings().raw_store_uri)


def lake_store() -> ObjectStore:
    return store_from_uri(get_settings().lake_store_uri)


def export_store() -> ObjectStore:
    return store_from_uri(get_settings().export_store_uri)
