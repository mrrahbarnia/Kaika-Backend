# import asyncio
# import hashlib
# from dataclasses import dataclass
# from typing import Any, BinaryIO, cast

# import boto3
# from botocore.config import Config
# from mypy_boto3_s3 import S3Client


# class PdfStorageError(ValueError):
#     pass


# @dataclass(frozen=True)
# class StoredPdf:
#     size_bytes: int
#     sha256: str


# class S3PdfStorage:
#     def __init__(
#         self,
#         *,
#         endpoint_url: str | None,
#         region: str,
#         bucket: str,
#         access_key: str | None,
#         secret_key: str | None,
#         use_ssl: bool,
#         force_path_style: bool,
#         max_pdf_bytes: int,
#     ) -> None:
#         self._endpoint_url = endpoint_url
#         self._region = region
#         self._access_key = access_key
#         self._secret_key = secret_key
#         self._use_ssl = use_ssl
#         self._force_path_style = force_path_style
#         self._client_instance: S3Client | None = None
#         self._bucket = bucket
#         self._max_pdf_bytes = max_pdf_bytes

#     async def upload_pdf(
#         self,
#         *,
#         object_key: str,
#         filename: str,
#         content_type: str | None,
#         stream: BinaryIO,
#     ) -> StoredPdf:
#         if not filename.strip() or len(filename) > 255:
#             raise PdfStorageError("PDF filename is invalid")
#         if content_type not in (None, "application/pdf"):
#             raise PdfStorageError("uploaded file must use application/pdf")
#         stored = await asyncio.to_thread(self._inspect, stream)
#         await asyncio.to_thread(stream.seek, 0)
#         await asyncio.to_thread(
#             self._upload,
#             stream,
#             object_key,
#             stored.sha256,
#         )
#         return stored

#     async def delete(self, object_key: str) -> None:
#         await asyncio.to_thread(self._delete, object_key)

#     async def download(self, object_key: str, destination: str) -> None:
#         await asyncio.to_thread(self._download, object_key, destination)

#     def _upload(self, stream: BinaryIO, object_key: str, sha256: str) -> None:
#         self._client().upload_fileobj(
#             stream,
#             self._bucket,
#             object_key,
#             ExtraArgs={
#                 "ContentType": "application/pdf",
#                 "Metadata": {"sha256": sha256},
#             },
#         )

#     def _delete(self, object_key: str) -> None:
#         self._client().delete_object(Bucket=self._bucket, Key=object_key)

#     def _download(self, object_key: str, destination: str) -> None:
#         self._client().download_file(self._bucket, object_key, destination)

#     def _client(self) -> S3Client:
#         if self._client_instance is None:
#             addressing_style = "path" if self._force_path_style else "auto"
#             common: dict[str, Any] = {
#                 "endpoint_url": self._endpoint_url,
#                 "region_name": self._region,
#                 "use_ssl": self._use_ssl,
#                 "config": Config(s3=cast(Any, {"addressing_style": addressing_style})),
#             }
#             if self._access_key is not None and self._secret_key is not None:
#                 common["aws_access_key_id"] = self._access_key
#                 common["aws_secret_access_key"] = self._secret_key
#             self._client_instance = boto3.client("s3", **common)
#         return self._client_instance

#     def _inspect(self, stream: BinaryIO) -> StoredPdf:
#         stream.seek(0)
#         first = stream.read(5)
#         if first != b"%PDF-":
#             raise PdfStorageError("uploaded content is not a PDF")
#         digest = hashlib.sha256()
#         digest.update(first)
#         size = len(first)
#         while chunk := stream.read(1024 * 1024):
#             size += len(chunk)
#             if size > self._max_pdf_bytes:
#                 raise PdfStorageError("PDF exceeds the configured size limit")
#             digest.update(chunk)
#         if size <= 5:
#             raise PdfStorageError("PDF is empty")
#         return StoredPdf(size_bytes=size, sha256=digest.hexdigest())
