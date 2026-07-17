from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, BinaryIO, Dict

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from app.config import Settings


class StorageError(RuntimeError):
    pass


class ObjectStorage:
    def __init__(self, config: Settings):
        self.config = config
        self.backend = config.storage_backend
        self._client = None
        if self.backend == "r2":
            if not config.r2_configured:
                raise StorageError("R2 is selected but its credentials are incomplete")
            self._client = boto3.client(
                "s3",
                endpoint_url=config.r2_endpoint_url,
                aws_access_key_id=config.r2_access_key_id,
                aws_secret_access_key=config.r2_secret_access_key,
                region_name="auto",
                config=Config(signature_version="s3v4"),
            )

    def _local_path(self, key: str) -> Path:
        path = (self.config.local_storage_dir / key).resolve()
        if self.config.local_storage_dir not in path.parents:
            raise StorageError("Invalid storage key")
        return path

    def presign_put(self, key: str, content_type: str) -> str:
        if self.backend != "r2" or not self._client:
            return ""
        return self._client.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": self.config.r2_bucket_name,
                "Key": key,
                "ContentType": content_type,
            },
            ExpiresIn=3600,
        )

    def presign_get(self, key: str, expires: int = 3600) -> str:
        if self.backend != "r2" or not self._client:
            return str(self._local_path(key))
        return self._client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.config.r2_bucket_name, "Key": key},
            ExpiresIn=expires,
        )

    def put_fileobj(self, fileobj: BinaryIO, key: str, content_type: str) -> None:
        if self.backend == "r2" and self._client:
            self._client.upload_fileobj(
                fileobj,
                self.config.r2_bucket_name,
                key,
                ExtraArgs={"ContentType": content_type},
            )
            return
        destination = self._local_path(key)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("wb") as target:
            shutil.copyfileobj(fileobj, target, length=1024 * 1024)

    def put_path(self, source: Path, key: str, content_type: str) -> None:
        with source.open("rb") as handle:
            self.put_fileobj(handle, key, content_type)

    def exists(self, key: str) -> bool:
        if self.backend == "r2" and self._client:
            try:
                self._client.head_object(Bucket=self.config.r2_bucket_name, Key=key)
                return True
            except ClientError:
                return False
        return self._local_path(key).is_file()

    def delete(self, key: str) -> None:
        if not key:
            return
        if self.backend == "r2" and self._client:
            self._client.delete_object(Bucket=self.config.r2_bucket_name, Key=key)
            return
        self._local_path(key).unlink(missing_ok=True)

    def usage(self) -> Dict[str, Any]:
        if self.backend == "r2" and self._client:
            total = 0
            count = 0
            paginator = self._client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self.config.r2_bucket_name):
                for item in page.get("Contents", []):
                    total += int(item.get("Size", 0))
                    count += 1
            return {"backend": "r2", "bytes": total, "objects": count}
        files = [path for path in self.config.local_storage_dir.rglob("*") if path.is_file()]
        return {
            "backend": "local",
            "bytes": sum(path.stat().st_size for path in files),
            "objects": len(files),
        }
