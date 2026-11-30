import os
import unittest
from uuid import uuid4
from recipe_permissions import recipe_permissions


class RecipePermissionTests(unittest.TestCase):
    def test_firestore_policy_matches_sqlite_access_predicate(self):
        import itertools
        import sqlite3
        from contextlib import closing

        with closing(sqlite3.connect(":memory:")) as connection:
            for owner, member, guest, author, shush in itertools.product((0, 1), repeat=5):
                expected = connection.execute(
                    """SELECT ((:owner OR :member) AND :author)
                       OR (NOT :shush AND (:owner OR :member OR :guest)),
                       (:owner OR :member) AND :author""",
                    dict(owner=owner, member=member, guest=guest, author=author, shush=shush),
                ).fetchone()
                recipe = {"tin": 1, "author": 1 if author else 2, "shush": shush}
                tin = {"id": 1, "owner": 1 if owner else 2}
                with self.subTest(owner=owner, member=member, guest=guest, author=author, shush=shush):
                    self.assertEqual(recipe_permissions(recipe, tin, 1, member=bool(member), guest=bool(guest)),
                                     expected)
        self.assertEqual(recipe_permissions({"tin": 1}, None, 1), (False, False))


@unittest.skipUnless(
    os.environ.get("FIRESTORE_EMULATOR_HOST") and os.environ.get("STORAGE_EMULATOR_HOST"),
    "Start the Firestore and Storage emulators",
)
class FirestoreStoreTests(unittest.TestCase):
    def test_new_connection_reads_shared_data_and_private_photo(self):
        from firestore_store import FirestoreBackend, FirestoreStore

        namespace = f"test-{uuid4().hex}"
        args = ("demo-family-tin", namespace, "demo-family-tin.appspot.com")
        backend = FirestoreBackend(*args)
        content = b"\x89PNG\r\n\x1a\n" + b"photo fixture"

        def write(store):
            author = store.put("users", email="baker@example.com", nickname="Baker", password="")
            member = store.put("users", email="member@example.com", nickname="Member", password="")
            store.put("firebase_identities", uid="firebase-test-uid", user=author)
            tin = store.put("tins", owner=author, name="Family Tin", kind="family")
            store.put("members", tin=tin, user=member)
            store.put("invites", token="test-invite", tin=tin, email="guest@example.com", expires=2000000000)
            recipe = store.put("recipes", tin=tin, author=author, name="Cake", shush=0)
            photo = store.put("photos", recipe=recipe, mime="image/png", data=content)
            store.put("favorites", user=member, recipe=recipe)
            self.assertEqual(store.find("members", tin=tin, user=member), [{"tin": tin, "user": member}])
            store.commit()
            return author, member, tin, recipe, photo

        author, member, tin, recipe, photo = backend.transaction(write)
        reopened = FirestoreBackend(*args)
        store = FirestoreStore(reopened)
        self.assertEqual(store.find("firebase_identities", uid="firebase-test-uid")[0]["user"], author)
        self.assertEqual(store.find("recipes", tin=tin)[0]["id"], recipe)
        self.assertEqual(store.find("members", user=member)[0]["tin"], tin)
        self.assertEqual(store.find("invites", email="guest@example.com")[0]["token"], "test-invite")
        self.assertEqual(store.find("favorites", user=member)[0]["recipe"], recipe)
        metadata = store.find("photos", id=photo)[0]
        self.assertNotIn("data", metadata)
        self.assertEqual(store.photo_data(metadata), content)
        with self.assertRaises(ValueError):
            store.photo_data({"object": "family-tin/another-namespace/private-photo"})

        def discard(transaction):
            transaction.delete("favorites", user=member, recipe=recipe)
            self.assertFalse(transaction.find("favorites", user=member, recipe=recipe))

        reopened.transaction(discard)
        self.assertTrue(store.find("favorites", user=member, recipe=recipe))

        def remove(transaction):
            transaction.delete("favorites", user=member, recipe=recipe)
            transaction.commit()

        reopened.transaction(remove)
        self.assertFalse(store.find("favorites", user=member, recipe=recipe))
