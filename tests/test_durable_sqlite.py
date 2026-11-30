import io
import os
import re
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import test_sharing


@unittest.skipUnless(
    os.environ.get("FIRESTORE_EMULATOR_HOST") and os.environ.get("STORAGE_EMULATOR_HOST"),
    "Start the Firestore and Storage emulators",
)
class DurableSQLiteTests(unittest.TestCase):
    def config(self):
        return {
            "FAMILY_TIN_DURABLE_STORAGE": "1",
            "FAMILY_TIN_FIREBASE_PROJECT": "demo-family-tin",
            "FAMILY_TIN_PHOTO_BUCKET": "demo-family-tin.appspot.com",
            "FAMILY_TIN_NAMESPACE": f"durable-{uuid4().hex}",
        }

    def test_stale_writes_cannot_replace_committed_data(self):
        from durable_sqlite import ConcurrentSave, DurableSQLite
        from firestore_store import FirestoreBackend

        config = self.config()
        backend = FirestoreBackend(config["FAMILY_TIN_FIREBASE_PROJECT"],
                                   config["FAMILY_TIN_NAMESPACE"], config["FAMILY_TIN_PHOTO_BUCKET"])
        repository = DurableSQLite(backend, Path("schema.sql").read_text(encoding="utf-8"))
        repository.initialize()
        with closing(repository.connect()) as first, closing(repository.connect()) as stale:
            first.execute("INSERT INTO users(email,nickname,password) VALUES('first@example.com','First','')")
            stale.execute("INSERT INTO users(email,nickname,password) VALUES('stale@example.com','Stale','')")
            first.commit()
            with self.assertRaises(ConcurrentSave):
                stale.commit()
        with closing(repository.connect()) as connection:
            self.assertEqual(connection.execute("SELECT nickname FROM users").fetchall(), [("First",)])

    def test_app_data_permissions_and_session_survive_new_instance(self):
        fixture = test_sharing.SharingTests()
        self.addCleanup(fixture.doCleanups)
        config = self.config()

        def sign_in(app, uid):
            client = app.test_client()
            client.get("/login")
            account = {"localId": uid, "email": f"{uid}@example.com", "emailVerified": True,
                       "displayName": uid, "providerUserInfo": [{"providerId": "google.com"}]}
            with patch("firebase_auth.FirebaseAuth.lookup", return_value=account):
                self.assertEqual(fixture.post(client, "/login/google", id_token="fixture").location, "/")
            return client

        with patch.dict("os.environ", config):
            first = fixture.load_app("firebase")
            self.assertEqual(first.test_client().get("/api/health").json, {"status": "ok", "storage": "durable"})
            owner = sign_in(first, "owner")
            guest = sign_in(first, "guest")
            family = fixture.post(owner, "/settings/family", name="Family", return_to_tin="1").location
            tin = int(family.split("source=")[1])
            invite = f"/settings/tin/{tin}/invite"
            fixture.post(owner, invite, email="guest@example.com")
            inbox = guest.get("/settings").text
            accept = re.search(r'action="(/settings/invitations/[^"]+/accept)"', inbox)[1]
            fixture.post(guest, accept)
            fixture.post(owner, invite, email="other@example.com")
            content = b"\x89PNG\r\n\x1a\nprivate bucket fixture"
            recipe = fixture.add_recipe(guest, tin, "Family Cake", photos=(io.BytesIO(content), "cake.png"))
            secret = fixture.add_recipe(guest, tin, "Private Pie", shush="on")
            copied = fixture.post(owner, f"{recipe}/copy").location
            second = fixture.load_app("firebase")
            restarted = second.test_client()
            restarted.set_cookie("session", owner.get_cookie("session").value)
            self.assertIn("Family Cake", restarted.get(recipe).text)
            self.assertEqual(restarted.get(secret).status_code, 404)
            self.assertEqual(restarted.get(f"{recipe}/edit").status_code, 403)
            self.assertIn("Family Cake", restarted.get(copied).text)
            self.assertEqual(restarted.get("/photo/2").data, content)
            outsider = sign_in(second, "other")
            self.assertTrue(outsider.get("/settings/invitations/status").json["pending"])
            self.assertEqual(outsider.get(recipe).status_code, 404)
            self.assertEqual(outsider.get("/photo/2").status_code, 404)
