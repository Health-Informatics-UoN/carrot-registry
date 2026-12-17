"""Blob storage for SSSOM files.

CR only needs Azure Blob Storage: Azurite locally, the storage account that
Mapper also uses on Azure (see infra/README.md, step 3). Mapper's
StorageService also supports S3 and reads spreadsheets; CR needs neither.
"""

from django.conf import settings


def blob_service_client():
    from azure.storage.blob import BlobServiceClient

    if settings.STORAGE_CONN_STRING:
        return BlobServiceClient.from_connection_string(settings.STORAGE_CONN_STRING)
    if settings.STORAGE_ACCOUNT_URL:
        from azure.identity import DefaultAzureCredential

        return BlobServiceClient(
            settings.STORAGE_ACCOUNT_URL, credential=DefaultAzureCredential()
        )
    raise RuntimeError("neither STORAGE_CONN_STRING nor STORAGE_ACCOUNT_URL is set")


class StorageService:
    """Read and write blobs. The client is created on first use, not at import."""

    def __init__(self):
        self._client = None

    @property
    def client(self):
        if self._client is None:
            self._client = blob_service_client()
        return self._client

    def get_file(self, key: str, container: str) -> bytes:
        blob = self.client.get_blob_client(container=container, blob=key)
        return blob.download_blob().readall()

    def upload_file(
        self, key: str, container: str, data: bytes, content_type: str
    ) -> None:
        from azure.storage.blob import ContentSettings

        blob = self.client.get_blob_client(container=container, blob=key)
        blob.upload_blob(
            data,
            overwrite=True,
            content_settings=ContentSettings(content_type=content_type),
        )
