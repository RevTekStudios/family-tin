"""Copy a synthetic SQLite fixture into a local Firestore emulator."""

import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from google.auth.credentials import AnonymousCredentials
from google.cloud import firestore
from firestore_store import FirestoreBackend, KEYS


TABLE_KEYS = {
    "users": ("id",),
    "user_themes": ("user",),
    "firebase_identities": ("uid",),
    "tins": ("id",),
    "members": ("tin", "user"),
    "shares": ("tin", "user"),
    "invites": ("token",),
    "invite_senders": ("token",),
    "transfers": ("tin",),
    "recipes": ("id",),
    "photos": ("id",),
    "photo_objects": ("photo",),
    "favorites": ("user", "recipe"),
    "saved_ingredients": ("user", "key"),
    "collections": ("id",),
    "collection_recipes": ("collection", "recipe"),
}
PHOTO_CHUNK_SIZE = 512 * 1024


def document_key(record, columns):
    return "-".join(quote(str(record[column]), safe="") for column in columns)


def emulator_client():
    endpoint = os.environ.get("FIRESTORE_EMULATOR_HOST", "")
    if not re.fullmatch(r"127\.0\.0\.1:[1-9][0-9]{0,4}", endpoint):
        raise RuntimeError("Set FIRESTORE_EMULATOR_HOST to the local Firestore emulator.")
    return firestore.Client(project="demo-family-tin", credentials=AnonymousCredentials())


def copy_fixture(source):
    """Create a new isolated import and record completion only after all writes."""
    source = Path(source).resolve(strict=True)
    instance = Path(__file__).resolve().with_name("instance").resolve()
    if source.is_relative_to(instance):
        raise ValueError("Use a disposable fixture outside the instance folder.")
    client = emulator_client()
    run = client.collection("rehearsals").document(uuid4().hex)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN")
        counts = {}
        for table, keys in TABLE_KEYS.items():
            counts[table] = 0
            for row in connection.execute(f"SELECT * FROM {table}"):
                record = dict(row)
                key = document_key(record, keys)
                doc = run.collection(table).document(key)
                if table == "photos":
                    data = record.pop("data")
                    batch = client.batch()
                    chunks = doc.collection("chunks")
                    chunk_count = 0
                    for offset in range(0, len(data), PHOTO_CHUNK_SIZE):
                        batch.set(chunks.document(str(chunk_count)), {"data": data[offset:offset + PHOTO_CHUNK_SIZE]})
                        chunk_count += 1
                    batch.set(doc, {**record, "chunks": chunk_count})
                    batch.commit()
                else:
                    doc.set(record)
                counts[table] += 1
    run.set({"counts": counts})
    return run


def rehearse_runtime_import(source):
    """Populate an isolated emulator namespace in the runtime document format."""
    source = Path(source).resolve(strict=True)
    instance = Path(__file__).resolve().with_name("instance").resolve()
    if source.is_relative_to(instance):
        raise ValueError("Use a disposable fixture outside the instance folder.")
    if not os.environ.get("FIRESTORE_EMULATOR_HOST") or not os.environ.get("STORAGE_EMULATOR_HOST"):
        raise RuntimeError("Start the local Firestore and Storage emulators.")
    backend = FirestoreBackend("demo-family-tin", f"import-{uuid4().hex}", "demo-family-tin.appspot.com")
    counts = {}
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN")
        if connection.execute("SELECT 1 FROM photo_objects LIMIT 1").fetchone():
            raise ValueError("This rehearsal expects inline SQLite photos.")
        for table in KEYS:
            if table == "preferences":
                continue
            cursor = connection.execute(f"SELECT * FROM {table}")
            counts[table] = 0
            while batch := cursor.fetchmany(1 if table == "photos" else 150):
                def import_batch(store):
                    for record in batch:
                        store.put(table, **dict(record))
                    store.commit()

                backend.transaction(import_batch)
                counts[table] += len(batch)
    backend.root.set({"import_complete": True, "counts": counts})
    return backend
