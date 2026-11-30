import hashlib
import json
import os
import re
from uuid import uuid4


KEYS = {
    "users": ("id",), "user_themes": ("user",), "firebase_identities": ("uid",),
    "tins": ("id",), "members": ("tin", "user"), "shares": ("tin", "user"),
    "invites": ("token",), "invite_senders": ("token",), "transfers": ("tin",),
    "recipes": ("id",), "photos": ("id",), "favorites": ("user", "recipe"),
    "saved_ingredients": ("user", "key"), "collections": ("id",),
    "collection_recipes": ("collection", "recipe"),
}


class FirestoreBackend:
    def __init__(self, project, namespace, bucket):
        from google.auth.credentials import AnonymousCredentials
        from google.cloud import firestore, storage

        emulator = os.environ.get("FIRESTORE_EMULATOR_HOST")
        storage_emulator = os.environ.get("STORAGE_EMULATOR_HOST")
        if emulator or storage_emulator:
            if not (project.startswith("demo-") and
                    re.fullmatch(r"127\.0\.0\.1:\d+", emulator or "") and
                    re.fullmatch(r"http://127\.0\.0\.1:\d+", storage_emulator or "")):
                raise RuntimeError("Use a demo project with both Firebase emulators on localhost.")
            credentials = AnonymousCredentials()
        else:
            if project != "family-tin" or bucket != "family-tin.firebasestorage.app":
                raise RuntimeError("Configure the Family Tin Firebase project and private photo bucket.")
            credentials = None
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,79}", namespace):
            raise RuntimeError("Configure a valid Firestore namespace.")
        self.client = firestore.Client(project=project, credentials=credentials)
        self.root = self.client.collection("family_tin").document(namespace)
        self.bucket = storage.Client(project=project, credentials=credentials).bucket(bucket)
        self.photo_prefix = f"family-tin/{namespace}/photos/"

    def transaction(self, callback):
        from google.cloud.firestore import transactional

        @transactional
        def run(transaction):
            store = FirestoreStore(self, transaction)
            result = callback(store)
            store.flush()
            return result

        # Flask handlers may call Firebase Auth or upload photos. Retrying the
        # entire handler would repeat those operations.
        return run(self.client.transaction(max_attempts=1))


class FirestoreStore:
    def __init__(self, backend, transaction=None):
        self.backend = backend
        self.transaction = transaction
        self.pending = {}
        self.committed = False

    def reference(self, table, record):
        key = json.dumps([record[column] for column in KEYS[table]], separators=(",", ":"))
        return self.backend.root.collection(table).document(hashlib.sha256(key.encode()).hexdigest())

    def find(self, table, **where):
        from google.cloud.firestore_v1.base_query import FieldFilter

        collection = self.backend.root.collection(table)
        if all(column in where for column in KEYS[table]):
            ref = self.reference(table, where)
            snapshots = [ref.get(transaction=self.transaction)]
        else:
            query = collection
            for column, value in where.items():
                if table != "collections" or column != "name":
                    query = query.where(filter=FieldFilter(column, "==", value))
            snapshots = query.stream(transaction=self.transaction)
        records = {snap.reference: snap.to_dict() for snap in snapshots if snap.exists}
        records.update((ref, record) for ref, record in self.pending.items() if ref.parent == collection)
        return [record for record in records.values() if record is not None and all(
            record.get(column, "").lower() == value.lower() if table == "collections" and column == "name"
            else record.get(column) == value for column, value in where.items()
        )]

    def put(self, table, **record):
        if KEYS[table] == ("id",) and "id" not in record:
            # Numeric routes and legacy imports retain their current identifiers.
            record = {**record, "id": int(uuid4().hex[:13], 16) or 1}
        if table == "photos" and "data" in record:
            data = record["data"]
            path = self.backend.photo_prefix + uuid4().hex
            self.backend.bucket.blob(path).upload_from_string(
                data, content_type=record["mime"], if_generation_match=0, timeout=20,
            )
            record = {key: value for key, value in record.items() if key != "data"}
            record["object"] = path
        self.pending[self.reference(table, record)] = record
        return record.get("id")

    def delete(self, table, **where):
        for record in self.find(table, **where):
            self.pending[self.reference(table, record)] = None

    def commit(self):
        self.committed = True

    def flush(self):
        if not self.committed:
            return
        for reference, record in self.pending.items():
            if record is None:
                self.transaction.delete(reference)
            else:
                self.transaction.set(reference, record)

    def photo_data(self, record):
        path = record["object"]
        if not path.startswith(self.backend.photo_prefix):
            raise ValueError("Photo belongs to another data namespace.")
        return self.backend.bucket.blob(path).download_as_bytes(timeout=20)
