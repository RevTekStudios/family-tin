import os
import re
from uuid import uuid4


class PhotoStoreError(Exception):
    pass


class PhotoBucket:
    def __init__(self, project, bucket, namespace):
        from google.auth.credentials import AnonymousCredentials
        from google.cloud import storage

        endpoint = os.environ.get("STORAGE_EMULATOR_HOST")
        if endpoint:
            if not project.startswith("demo-") or not re.fullmatch(r"http://127\.0\.0\.1:\d+", endpoint):
                raise RuntimeError("Use a demo project and a localhost Storage emulator.")
            credentials = AnonymousCredentials()
        else:
            if (project, bucket) != ("family-tin", "family-tin.firebasestorage.app"):
                raise RuntimeError("Configure the private Family Tin photo bucket.")
            credentials = None
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,79}", namespace):
            raise RuntimeError("Configure a valid photo namespace.")
        self.bucket = storage.Client(project=project, credentials=credentials).bucket(bucket)
        self.prefix = f"family-tin/{namespace}/photos/"

    def upload(self, data, mime):
        from google.api_core.exceptions import GoogleAPIError
        from requests.exceptions import RequestException

        name = self.prefix + uuid4().hex
        try:
            self.bucket.blob(name).upload_from_string(
                data, content_type=mime, if_generation_match=0, timeout=20,
            )
        except (GoogleAPIError, RequestException) as error:
            raise PhotoStoreError("Could not upload a recipe photo.") from error
        return name

    def download(self, name):
        from google.api_core.exceptions import GoogleAPIError
        from requests.exceptions import RequestException

        if not name.startswith(self.prefix):
            raise ValueError("Photo belongs to another data namespace.")
        try:
            return self.bucket.blob(name).download_as_bytes(timeout=20)
        except (GoogleAPIError, RequestException) as error:
            raise PhotoStoreError("Could not read a recipe photo.") from error
