import hashlib
import secrets
import sqlite3
from contextlib import closing
from uuid import uuid4


class DurableStorageError(Exception):
    pass


class ConcurrentSave(DurableStorageError):
    pass


class SnapshotConnection(sqlite3.Connection):
    def commit(self):
        super().commit()
        if self.total_changes != self.saved_changes:
            self.version = self.repository.publish(self.version, self.serialize())
            self.saved_changes = self.total_changes


class DurableSQLite:
    """Store immutable SQLite snapshots privately, with a Firestore commit pointer."""

    def __init__(self, backend, schema):
        self.backend = backend
        self.head = backend.root.collection("state").document("database")
        self.history = backend.root.collection("database_versions")
        self.session = backend.root.collection("state").document("session")
        self.bucket = backend.photos.bucket
        self.prefix = backend.photos.prefix.removesuffix("photos/") + "database/"
        self.schema = schema
        self.schema_hash = hashlib.sha256(schema.encode()).hexdigest()
        self.cached = (None, None)

    def session_key(self):
        from google.api_core.exceptions import AlreadyExists

        state = self.session.get()
        if not state.exists:
            key = secrets.token_hex(32)
            try:
                self.session.create({"key": key})
                return key
            except AlreadyExists:
                state = self.session.get()
        return state.to_dict()["key"]

    def read(self):
        snapshot = self.head.get(timeout=15)
        if not snapshot.exists:
            return None, None
        state = snapshot.to_dict()
        version = state["version"]
        cached_version, cached_data = self.cached
        if cached_version == version:
            return state, cached_data
        data = self.bucket.blob(self.prefix + version + ".sqlite3").download_as_bytes(timeout=20)
        if hashlib.sha256(data).hexdigest() != state["sha256"]:
            raise DurableStorageError("The current database snapshot failed its integrity check.")
        self.cached = (version, data)
        return state, data

    def publish(self, previous, data):
        from google.api_core.exceptions import GoogleAPIError
        from google.cloud.firestore import SERVER_TIMESTAMP, transactional
        from requests.exceptions import RequestException

        version = uuid4().hex
        metadata = {"version": version, "sha256": hashlib.sha256(data).hexdigest(),
                    "schema": self.schema_hash, "saved_at": SERVER_TIMESTAMP}

        @transactional
        def advance(transaction):
            current = self.head.get(transaction=transaction, timeout=15)
            if (current.to_dict()["version"] if current.exists else None) != previous:
                raise ConcurrentSave("Someone saved a change first. Reload and try again.")
            transaction.set(self.head, metadata)
            transaction.create(self.history.document(version), metadata)

        try:
            self.bucket.blob(self.prefix + version + ".sqlite3").upload_from_string(
                data, content_type="application/x-sqlite3", if_generation_match=0, timeout=25,
            )
            advance(self.backend.client.transaction())
        except (GoogleAPIError, RequestException) as error:
            raise DurableStorageError("Could not confirm the database save.") from error
        self.cached = (version, data)
        return version

    def initialize(self):
        for _ in range(4):
            state, data = self.read()
            if state and state["schema"] == self.schema_hash:
                return
            with closing(sqlite3.connect(":memory:")) as connection:
                if data is not None:
                    connection.deserialize(data)
                connection.executescript(self.schema)
                try:
                    self.publish(state["version"] if state else None, connection.serialize())
                    return
                except ConcurrentSave:
                    continue
        raise DurableStorageError("Could not initialize the durable database.")

    def connect(self):
        from google.api_core.exceptions import GoogleAPIError
        from requests.exceptions import RequestException

        try:
            state, data = self.read()
        except (GoogleAPIError, RequestException) as error:
            raise DurableStorageError("Could not open the durable database.") from error
        if not state or state["schema"] != self.schema_hash:
            raise DurableStorageError("The durable database schema is unavailable for this revision.")
        connection = sqlite3.connect(":memory:", factory=SnapshotConnection)
        try:
            connection.deserialize(data)
            connection.repository = self
            connection.version = state["version"]
            connection.saved_changes = connection.total_changes
            return connection
        except Exception:
            connection.close()
            raise
