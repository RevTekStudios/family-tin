import importlib.util
import io
import json
import os
import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.request import urlopen
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]


class SharingTests(unittest.TestCase):
    def setUp(self):
        self.app = self.load_app()
        self.owner = self.register("owner")
        self.guest = self.register("guest")
        self.other = self.register("other")

    def load_app(self, auth_mode="sqlite"):
        directory = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(directory.cleanup)
        self.database_path = Path(directory.name) / "family-tin.sqlite3"
        spec = importlib.util.spec_from_file_location("app", ROOT / "app.py")
        module = importlib.util.module_from_spec(spec)
        with patch.dict("os.environ", {
            "FAMILY_TIN_DATA": directory.name,
            "FAMILY_TIN_HTTPS": "0",
            "FAMILY_TIN_AUTH": auth_mode,
            "FAMILY_TIN_FIREBASE_API_KEY": "test-api-key",
        }):
            spec.loader.exec_module(module)
        module.app.testing = True
        return module.app

    def register(self, nickname):
        client = self.app.test_client()
        client.get("/register")
        response = self.post(
            client, "/register", nickname=nickname,
            email=f"{nickname}@example.com", password="test-password",
        )
        self.assertEqual(response.location, "/")
        return client

    def post(self, client, path, **fields):
        with client.session_transaction() as session:
            csrf = session["csrf"]
        return client.post(path, data={"csrf": csrf, **fields})

    def add_recipe(self, client, tin, name, **fields):
        response = self.post(client, "/recipe/new", tin=tin, name=name, **fields)
        self.assertEqual(response.status_code, 302)
        self.assertRegex(response.location, r"^/recipe/\d+$")
        return response.location

    def invite_guest(self, tin):
        self.assertEqual(self.post(
            self.owner, f"/settings/tin/{tin}/invite", email="guest@example.com",
        ).location, "/settings")
        self.assertTrue(self.guest.get("/settings/invitations/status").json["pending"])
        self.assertIn("Settings, pending invitations", self.guest.get("/").text)
        self.assertFalse(self.other.get("/settings/invitations/status").json["pending"])
        pattern = r'action="(/settings/invitations/[^"]+/accept)"'
        inbox = self.guest.get("/settings").text
        self.assertRegex(inbox, pattern)
        self.assertNotRegex(self.other.get("/settings").text, pattern)
        accept_path = re.search(pattern, inbox)[1]
        self.assertEqual(self.post(self.other, accept_path).location, "/settings")
        self.assertEqual(self.post(self.guest, accept_path).location, f"/?source={tin}")
        self.assertFalse(self.guest.get("/settings/invitations/status").json["pending"])

    def test_account_deletion_request_is_discoverable_without_sign_in(self):
        settings = self.owner.get("/settings").text
        self.assertIn('href="/account-deletion">Delete account</a>', settings)
        visitor = self.app.test_client()
        privacy = visitor.get("/privacy")
        self.addCleanup(privacy.close)
        self.assertEqual(privacy.status_code, 200)
        self.assertIn('href="/account-deletion"', privacy.text)
        request_page = visitor.get("/account-deletion")
        self.addCleanup(request_page.close)
        self.assertEqual(request_page.status_code, 200)
        self.assertNotIn("Set-Cookie", request_page.headers)
        self.assertIn("mailto:support@revtekstudios.app?", request_page.text)
        self.assertEqual(self.owner.get("/settings").status_code, 200)

    def test_personal_sharing_keeps_shush_recipes_private(self):
        shared = self.add_recipe(self.owner, 1, "Shared Biscuits")
        private = self.add_recipe(self.owner, 1, "Secret Pie", shush="on")
        self.assertEqual(self.guest.get(shared).status_code, 404)
        self.invite_guest(1)
        self.assertEqual(self.guest.get(shared).status_code, 200)
        self.assertEqual(self.guest.get(private).status_code, 404)
        self.assertEqual(self.post(self.guest, f"{private}/copy").status_code, 404)
        home = self.guest.get("/").text
        self.assertIn("Shared Biscuits", home)
        self.assertNotIn("Secret Pie", home)
        self.assertEqual(self.other.get(shared).status_code, 404)
        self.assertEqual(self.post(self.guest, "/recipe/new", tin=1, name="Guest").status_code, 403)

    def test_tin_opens_once_after_sign_in(self):
        self.post(self.owner, "/logout")
        login = self.owner.get("/login").text
        self.assertIn('class="tin-cover ', login)
        self.assertNotIn("open-tin", login)
        self.assertEqual(self.post(
            self.owner, "/login", email="owner@example.com", password="test-password",
        ).location, "/")
        self.assertIn("opening-cover", self.owner.get("/").text)
        self.assertNotIn("opening-cover", self.owner.get("/").text)

    def test_theme_is_saved_per_account(self):
        self.assertIn('data-theme="cranberry"', self.owner.get("/").text)
        self.assertEqual(self.post(self.owner, "/settings/appearance", theme="blue").location, "/settings")
        self.assertIn('data-theme="blue"', self.owner.get("/").text)
        self.assertIn('value="blue" selected', self.owner.get("/settings").text)
        self.assertIn('data-theme="cranberry"', self.guest.get("/").text)
        self.assertEqual(self.post(self.owner, "/settings/appearance", theme="purple").status_code, 400)
        self.post(self.owner, "/logout")
        self.assertIn('data-theme="cranberry"', self.owner.get("/login").text)
        self.post(self.owner, "/login", email="owner@example.com", password="test-password")
        self.assertIn('data-theme="blue"', self.owner.get("/").text)
        self.assertEqual(self.post(self.owner, "/settings/appearance", theme="green").location, "/settings")
        self.assertIn('data-theme="green"', self.owner.get("/").text)

    def test_collections_link_existing_recipes_and_preserve_permissions(self):
        own = self.add_recipe(self.guest, 2, "Guest Salad")
        shared = self.add_recipe(self.owner, 1, "Shared Bread")
        private = self.add_recipe(self.owner, 1, "Private Pie", shush="on")
        self.assertEqual(self.post(self.guest, "/settings/profile", nickname="Betty").location, "/settings")
        self.assertIn("Betty&#39;s Tin", self.guest.get("/recipe/new").text)
        self.invite_guest(1)
        tab = self.guest.get("/?tab=collections").text
        self.assertIn("New Collection", tab)
        self.assertNotIn("Add Recipe", tab)
        created = self.post(self.guest, "/collections/new", name="Sunday Dinner")
        collection = created.location
        self.assertRegex(collection, r"^/collections/\d+$")
        self.assertEqual(self.post(self.guest, "/collections/new", name="sunday dinner").location, collection)
        contents = self.guest.get(collection).text
        self.assertIn("Add Existing Recipe", contents)
        self.assertIn("Guest Salad", contents)
        self.assertIn("Shared Bread", contents)
        self.assertNotIn("Private Pie", contents)
        self.assertEqual(self.other.get(collection).status_code, 404)
        self.assertEqual(self.post(self.other, collection, recipe=1).status_code, 404)
        self.assertEqual(self.post(self.guest, collection, recipe=private.rsplit("/", 1)[1]).status_code, 404)
        for path in (own, shared, shared):
            self.assertEqual(self.post(self.guest, collection, recipe=path.rsplit("/", 1)[1]).location, collection)
        self.assertEqual(self.guest.get(collection).text.count(f'href="{shared}"'), 1)
        self.assertEqual(self.post(self.owner, f"{shared}/edit", name="Shared Bread", shush="on").location, shared)
        self.assertNotIn("Shared Bread", self.guest.get(collection).text)

    def test_existing_personal_tins_and_collection_labels_are_upgraded(self):
        recipe = self.add_recipe(self.owner, 1, "Holiday Pie")
        with closing(sqlite3.connect(self.database_path)) as connection, connection:
            connection.execute("UPDATE tins SET name='My Tin' WHERE id=1")
            connection.execute("UPDATE recipes SET collection='Holidays' WHERE id=1")
            for _ in range(2):
                connection.executescript((ROOT / "schema.sql").read_text())
            self.assertEqual(connection.execute("SELECT name FROM tins WHERE id=1").fetchone()[0], "owner's Tin")
            collection = connection.execute("SELECT id FROM collections WHERE owner=1").fetchone()[0]
        self.assertIn(f'href="{recipe}"', self.owner.get(f"/collections/{collection}").text)
        self.assertEqual(self.owner.get("/?tab=collections&collection=Holidays").location,
                         f"/collections/{collection}")

    def test_guided_recipe_saves_custom_ingredients_for_its_author(self):
        form = self.owner.get("/recipe/new")
        self.assertIn("Guided entry", form.text)
        self.assertIn("Manual entry", form.text)
        with self.owner.get("/static/ingredients.json") as response:
            catalog = response.json
        self.assertIn("All-purpose flour", catalog)
        self.assertIn("Ground beef", catalog)
        self.assertEqual(len(catalog), len({item.casefold() for item in catalog}))

        recipe = self.add_recipe(
            self.owner, 1, "Family Muffins", origin="Grandma",
            ingredients="4 cups All-purpose flour\n1 tsp House Spice / Blend",
            directions="Bake in the oven at 325°F for 45 minutes or until golden brown.",
            remembered_ingredients=json.dumps(["House Spice / Blend", "HOUSE SPICE / BLEND"]),
        )
        displayed = self.owner.get(recipe).text
        self.assertIn("4 cups All-purpose flour", displayed)
        self.assertIn("House Spice / Blend", displayed)
        self.assertIn("until golden brown", displayed)
        self.assertEqual(self.owner.get("/recipe/new").text.count("House Spice / Blend"), 1)
        self.assertNotIn("House Spice / Blend", self.guest.get("/recipe/new").text)
        rejected = self.post(self.owner, "/recipe/new", tin=1, name="Invalid Draft", remembered_ingredients='[""]')
        self.assertEqual(rejected.status_code, 400)
        self.assertNotIn("Invalid Draft", self.owner.get("/").text)

    def test_copy_can_be_edited_without_changing_original(self):
        original = self.add_recipe(self.owner, 1, "Original Bread")
        self.invite_guest(1)
        self.assertEqual(self.post(self.guest, f"{original}/edit", name="Changed").status_code, 403)
        response = self.post(self.guest, f"{original}/copy")
        self.assertEqual(response.status_code, 302)
        copy = response.location
        self.assertNotEqual(copy, original)
        self.assertIn("Original Bread", self.guest.get(copy).text)
        self.assertEqual(self.post(self.guest, f"{copy}/edit", name="Guest Bread").location, copy)
        self.assertIn("Guest Bread", self.guest.get(copy).text)
        self.assertIn("Original Bread", self.owner.get(original).text)
        self.assertEqual(self.owner.get(copy).status_code, 404)

    def test_family_recipes_stay_after_ownership_transfer_and_departure(self):
        self.assertEqual(self.post(self.owner, "/settings/family", name="Sunday Tin").location, "/settings")
        self.invite_guest(4)
        owner_recipe = self.add_recipe(self.owner, 4, "Sunday Soup")
        guest_recipe = self.add_recipe(self.guest, 4, "Sunday Bread")
        self.assertEqual(self.owner.get(guest_recipe).status_code, 200)
        self.assertEqual(self.guest.get(owner_recipe).status_code, 200)
        self.assertEqual(self.owner.get(f"{guest_recipe}/edit").status_code, 403)
        self.assertEqual(self.guest.get(f"{owner_recipe}/edit").status_code, 403)
        self.assertEqual(self.post(self.owner, "/settings/tin/4/leave").status_code, 403)
        options = self.owner.get("/?tab=family").text
        self.assertIn('aria-label="Options for Sunday Tin"', options)
        self.assertIn("Remove access", options)
        self.assertIn("Offer ownership", options)
        self.assertNotIn("Offer ownership", self.owner.get("/settings").text)
        self.assertEqual(self.post(self.owner, "/settings/tin/4/transfer", recipient=2,
                                   return_to_family="1").location, "/?tab=family")
        self.assertIn("Accept ownership", self.guest.get("/?tab=family").text)
        self.assertNotIn("Accept ownership", self.guest.get("/settings").text)
        self.assertEqual(self.post(self.other, "/settings/tin/4/accept").status_code, 403)
        self.assertEqual(self.post(self.guest, "/settings/tin/4/accept").location, "/settings")
        families = self.owner.get("/?tab=family").text
        self.assertIn("Leave Tin", families)
        self.assertIn("Your contributions will stay with the family.", families)
        self.assertNotIn('data-open-dialog="leave-family-4"', self.guest.get("/?tab=family").text)
        self.assertEqual(self.post(self.owner, "/settings/tin/4/leave", return_to_family="1").location,
                         "/?tab=family")
        self.assertNotIn('data-open-dialog="leave-family-4"', self.owner.get("/?tab=family").text)
        self.assertEqual(self.owner.get(owner_recipe).status_code, 404)
        self.assertIn("Sunday Soup", self.guest.get(owner_recipe).text)
        self.assertIn("Sunday Bread", self.guest.get(guest_recipe).text)

    def test_family_members_can_invite_and_new_users_can_join(self):
        home = self.owner.get("/").text
        self.assertLess(home.index("data-family-invite-tab"), home.index(">Collections</a>"))
        self.assertNotIn("+ New Family Tin", home)
        self.assertIn("+ New Family Tin", self.owner.get("/?tab=family").text)
        self.assertEqual(self.post(
            self.owner, "/settings/family", name="Sunday Tin", return_to_tin="1",
        ).location, "/?source=4")
        endpoint = "/settings/tin/4/invite"
        self.assertEqual(self.post(self.other, endpoint, email="new@example.com").status_code, 403)
        self.invite_guest(4)
        self.assertIn('aria-label="Open Sunday Tin"', self.guest.get("/?tab=family").text)
        self.assertEqual(self.post(
            self.guest, "/settings/tin/1/invite", email="new@example.com",
        ).status_code, 403)
        family = self.guest.get("/?source=4").text
        self.assertIn("Invite Family", family)
        self.assertIn("View Family", family)
        self.assertIn("Sunday Tin members", family)
        self.assertIn("<span>owner</span><small>Owner</small>", family)
        self.assertIn("<span>guest</span><small>Member</small>", family)
        self.assertNotIn("Sunday Tin members", self.other.get("/?source=4").text)
        self.assertIn('href="/recipe/new?tin=4"', family)
        self.assertIn('<option value="4" selected>', self.guest.get("/recipe/new?tin=4").text)

        self.assertEqual(self.post(
            self.guest, endpoint, email="new@example.com", return_to_tin="1",
        ).location, "/?source=4")
        confirmation = self.guest.get("/?source=4").text
        self.assertIn("Copy invite link", confirmation)
        self.assertIn('href="mailto:new@example.com?', confirmation)
        self.assertIn("Email invite", confirmation)
        self.assertIn('<span>new@example.com</span><small class="pending-invite-status">Pending</small>', confirmation)
        self.assertIn("Pending invitations", self.owner.get("/?source=4").text)
        self.assertNotIn("new@example.com", self.other.get("/?source=4").text)
        link = re.search(r'class="invite-link" value="http://localhost(/invite/[^"]+)"', confirmation)[1]
        new = self.app.test_client()
        preview = new.get(link)
        self.assertEqual(preview.status_code, 200)
        self.assertIn("Join Sunday Tin", preview.text)
        self.assertIn("Invited by guest", preview.text)
        self.assertIn("Create an account", preview.text)
        self.assertNotIn("new@example.com", preview.text)
        registered = self.post(new, "/register", nickname="New Baker",
                               email="new@example.com", password="test-password")
        self.assertEqual(registered.location, link)
        self.assertTrue(new.get("/settings/invitations/status").json["family_pending"])
        self.assertIn('class="family-invite-badge">Invite', new.get("/").text)
        inbox = new.get("/?tab=family").text
        self.assertIn("Family Tin invitations", inbox)
        self.assertIn("Invited by guest", inbox)
        accept = re.search(r'action="(/settings/invitations/[^"]+/accept)"', inbox)[1]
        self.assertEqual(self.post(new, accept).location, "/?source=4")
        self.assertFalse(new.get("/settings/invitations/status").json["family_pending"])
        self.assertNotIn("Pending invitations", self.owner.get("/?source=4").text)
        self.assertIn("<span>New Baker</span><small>Member</small>", new.get("/?source=4").text)
        contribution = self.add_recipe(new, 4, "Family Brownies")
        self.assertIn("Family Brownies", self.owner.get(contribution).text)
        self.assertEqual(self.owner.get(f"{contribution}/edit").status_code, 403)

        self.assertEqual(self.post(self.guest, endpoint, email="other@example.com", channel="text").location,
                         "/settings")
        text_confirmation = self.guest.get("/settings").text
        self.assertIn('href="sms:?body=', text_confirmation)
        self.assertIn("data-text-invite=", text_confirmation)
        self.assertIn("Text invite", text_confirmation)
        self.assertTrue(self.other.get("/settings/invitations/status").json["family_pending"])
        self.assertIn("Invited by guest", self.other.get("/settings").text)
        self.assertEqual(self.post(self.owner, "/settings/tin/4/remove/2").location, "/settings")
        self.assertFalse(self.other.get("/settings/invitations/status").json["pending"])
        self.assertEqual(self.post(self.guest, endpoint, email="another@example.com").status_code, 403)

    def test_automatic_email_invite_preserves_pending_invites_on_delivery_failure(self):
        self.post(self.owner, "/settings/family", name="Sunday Tin")
        endpoint = "/settings/tin/4/invite"
        route = self.app.view_functions["create_invite"].__wrapped__
        with patch.dict("os.environ", FAMILY_TIN_RESEND_API_KEY="test-key"):
            send = MagicMock()
            send.return_value.__enter__.return_value.status = 200
            with patch.dict(route.__globals__, urlopen=send):
                sent = self.post(self.owner, endpoint, email="guest@example.com")
                sent = self.owner.get(sent.location)
            request = send.call_args.args[0]
            payload = json.loads(request.data)
            self.assertEqual(payload["to"], ["guest@example.com"])
            self.assertIn("https://familytin.revtekstudios.app/invite/", payload["text"])
            self.assertIn("Invitation emailed", sent.text)
            self.assertNotIn("mailto:", sent.text)
            roster = self.owner.get("/?source=4").text
            resend_path = re.search(r'action="(/settings/tin/4/invite/[^"]+/resend)"', roster)[1]
            self.assertEqual(self.post(self.other, resend_path).status_code, 403)
            with patch.dict(route.__globals__, urlopen=send):
                resent = self.post(self.owner, resend_path)
            self.assertIn("Invitation emailed", self.owner.get(resent.location).text)
            replacement = json.loads(send.call_args.args[0].data)
            self.assertEqual(replacement["to"], payload["to"])
            self.assertNotEqual(replacement["text"], payload["text"])
            self.assertEqual(self.owner.get("/?source=4").text.count("<span>guest@example.com</span>"), 1)

            def fail(*_args, **_kwargs):
                raise OSError("simulated unavailable provider")

            with patch.dict(route.__globals__, urlopen=fail):
                failed = self.post(self.owner, endpoint, email="other@example.com")
                failed = self.owner.get(failed.location)
            self.assertIn("couldn&#39;t be confirmed", failed.text)
            self.assertIn("mailto:other@example.com?", failed.text)
        self.assertTrue(self.guest.get("/settings/invitations/status").json["family_pending"])
        self.assertTrue(self.other.get("/settings/invitations/status").json["family_pending"])

    def test_password_reset_uses_dedicated_sender_and_generic_confirmation(self):
        app = self.load_app("firebase")
        client = app.test_client()
        client.get("/forgot-password")
        reset_link = "https://family-tin.firebaseapp.com/__/auth/action?mode=resetPassword"
        route = app.view_functions["forgot_password"]
        with patch.dict("os.environ", FAMILY_TIN_RESEND_API_KEY="fake-key",
                        FAMILY_TIN_RESET_EMAIL_PROJECT="family-tin"):
            with patch("firebase_auth.FirebaseAuth.generate_password_reset_link", return_value=reset_link):
                send = MagicMock()
                send.return_value.__enter__.return_value.status = 200
                with patch.dict(route.__globals__, urlopen=send):
                    response = self.post(client, "/forgot-password", email="test@example.com")
            self.assertEqual(response.location, "/login")
            self.assertIn("If your account can be reset", client.get("/login").text)
            payload = json.loads(send.call_args.args[0].data)
            self.assertEqual(payload["from"], "The Family Tin <messages@revtekstudios.app>")
            self.assertEqual(payload["to"], ["test@example.com"])
            self.assertIn(reset_link, payload["text"])
            with patch("firebase_auth.FirebaseAuth.generate_password_reset_link",
                       side_effect=route.__globals__["AuthError"]("EMAIL_NOT_FOUND")):
                with patch.dict(route.__globals__, urlopen=send):
                    self.post(client, "/forgot-password", email="missing@example.com")
            self.assertIn("If your account can be reset", client.get("/login").text)
            self.assertEqual(send.call_count, 1)

    @unittest.skipUnless(os.environ.get("FIREBASE_AUTH_EMULATOR_HOST"), "Firebase Auth emulator is not running")
    def test_firebase_registration_requires_verified_email(self):
        app = self.load_app("firebase-emulator")
        client = app.test_client()
        email = f"{uuid4().hex}@example.com"
        credentials = {"email": email, "password": "test-password"}
        client.get("/register")
        self.assertEqual(self.post(client, "/register", nickname="Cookie Baker", **credentials).location, "/login")
        self.assertEqual(client.get("/").location, "/login")
        self.assertIn("Verify your email", self.post(client, "/login", **credentials).text)

        host = os.environ["FIREBASE_AUTH_EMULATOR_HOST"]
        with urlopen(f"http://{host}/emulator/v1/projects/demo-family-tin/oobCodes", timeout=5) as response:
            codes = json.load(response)["oobCodes"]
        code = next(item["oobCode"] for item in codes if item["email"] == email)
        from firebase_auth import FirebaseAuthEmulator
        FirebaseAuthEmulator(host).request("update", oobCode=code)

        self.assertIn("Check your email and password", self.post(
            client, "/login", email=email, password="wrong-password",
        ).text)
        self.assertEqual(self.post(client, "/login", **credentials).location, "/")
        self.assertIn("Cookie Baker", client.get("/settings").text)
        with closing(sqlite3.connect(self.database_path)) as connection:
            password, uid, name = connection.execute(
                """SELECT u.password, f.uid, t.name FROM users u
                   JOIN firebase_identities f ON f.user=u.id
                   JOIN tins t ON t.owner=u.id WHERE u.email=?""", (email,),
            ).fetchone()
        self.assertEqual(password, "")
        self.assertTrue(uid)
        self.assertEqual(name, "Cookie Baker's Tin")

        reset_client = app.test_client()
        reset_page = reset_client.get("/forgot-password")
        self.assertIn("Send reset link", reset_page.text)
        self.assertNotIn('type="password"', reset_page.text)
        self.assertEqual(reset_client.post("/forgot-password", data={"email": email}).status_code, 400)
        self.assertEqual(self.post(reset_client, "/forgot-password", email=email).location, "/login")
        self.assertIn("If your account can be reset", reset_client.get("/login").text)
        with urlopen(f"http://{host}/emulator/v1/projects/demo-family-tin/oobCodes", timeout=5) as response:
            codes = json.load(response)["oobCodes"]
        reset_code = next(item["oobCode"] for item in codes
                          if item["email"] == email and item["requestType"] == "PASSWORD_RESET")
        FirebaseAuthEmulator(host).request("resetPassword", oobCode=reset_code, newPassword="new-test-password")
        self.assertEqual(self.post(
            reset_client, "/login", email=email, password="new-test-password",
        ).location, "/")

    def test_google_sign_in_uses_verified_firebase_identity(self):
        app = self.load_app("firebase")
        client = app.test_client()
        response = client.get("/login")
        self.assertIn("Sign in with Google", response.text)
        self.assertIn("https://family-tin.firebaseapp.com", response.headers["Content-Security-Policy"])
        self.assertEqual(client.get("/api/health").json, {"status": "ok", "storage": "sqlite"})
        self.assertEqual(client.post("/login/google", data={"id_token": "fixture"}).status_code, 400)

        account = {
            "localId": "firebase-uid",
            "email": "baker@example.com",
            "emailVerified": False,
            "displayName": "Cookie Baker",
            "providerUserInfo": [{"providerId": "google.com"}],
        }
        with patch("firebase_auth.FirebaseAuth.lookup", return_value=account) as lookup:
            response = self.post(client, "/login/google", id_token="fixture")
            self.assertEqual(response.location, "/login")
            self.assertEqual(client.get("/").location, "/login")
            account["emailVerified"] = True
            self.assertEqual(self.post(client, "/login/google", id_token="fixture").location, "/")
            lookup.assert_called_with("fixture")
            self.assertIn("Cookie Baker", client.get("/settings").text)

            second = app.test_client()
            second.get("/login")
            account["localId"] = "different-firebase-uid"
            self.assertEqual(self.post(second, "/login/google", id_token="fixture").location, "/login")
            self.assertEqual(second.get("/").location, "/login")
        with closing(sqlite3.connect(self.database_path)) as connection:
            self.assertEqual(connection.execute("SELECT uid FROM firebase_identities").fetchall(), [("firebase-uid",)])

    def test_phone_login_reuses_existing_firebase_profile(self):
        app = self.load_app("firebase")
        client = app.test_client()
        login = client.get("/login")
        self.assertIn("Sign in with phone", login.text)
        self.assertIn("https://www.recaptcha.net", login.headers["Content-Security-Policy"])
        account = {
            "localId": "verified-uid", "email": "baker@example.com", "emailVerified": True,
            "displayName": "Baker", "providerUserInfo": [{"providerId": "google.com"}],
        }
        with patch("firebase_auth.FirebaseAuth.lookup", return_value=account):
            self.assertEqual(self.post(client, "/login/google", id_token="fixture").location, "/")
            self.assertIn('data-uid="verified-uid"', client.get("/settings").text)
            recipe = self.add_recipe(client, 1, "Favorite Cake")
            self.post(client, "/logout")
            client.get("/login")
            self.assertEqual(self.post(client, "/login/phone", id_token="fixture").location, "/login")
            account["phoneNumber"] = "+15555550123"
            self.assertEqual(self.post(client, "/login/phone", id_token="fixture").location, "/")
            self.assertIn("Favorite Cake", client.get(recipe).text)
            self.post(client, "/logout")
            client.get("/login")
            account["localId"] = "unlinked-uid"
            self.assertEqual(self.post(client, "/login/phone", id_token="fixture").location, "/login")

    @unittest.skipUnless(
        os.environ.get("FIRESTORE_EMULATOR_HOST") and os.environ.get("STORAGE_EMULATOR_HOST"),
        "Start the Firestore and Storage emulators",
    )
    def test_firestore_theme_survives_fresh_app_and_local_database(self):
        settings = {
            "FAMILY_TIN_FIRESTORE_PREFERENCES": "1",
            "FAMILY_TIN_FIREBASE_PROJECT": "demo-family-tin",
            "FAMILY_TIN_PHOTO_BUCKET": "demo-family-tin.appspot.com",
            "FAMILY_TIN_NAMESPACE": f"preferences-{uuid4().hex}",
        }
        def signed_in_client(app, uid):
            account = {
                "localId": uid, "email": f"{uid}@example.com", "emailVerified": True,
                "displayName": uid, "providerUserInfo": [{"providerId": "google.com"}],
            }
            client = app.test_client()
            client.get("/login")
            with patch("firebase_auth.FirebaseAuth.lookup", return_value=account):
                self.assertEqual(self.post(client, "/login/google", id_token="fixture").location, "/")
            return client

        with patch.dict("os.environ", settings):
            first = self.load_app("firebase")
            baker = signed_in_client(first, "baker")
            self.assertEqual(self.post(baker, "/settings/appearance", theme="blue").location, "/settings")
            second = self.load_app("firebase")
            other = signed_in_client(second, "other")
            self.assertIn('data-theme="cranberry"', other.get("/").text)
            baker = signed_in_client(second, "baker")
            self.assertIn('data-theme="blue"', baker.get("/").text)

    @unittest.skipUnless(os.environ.get("STORAGE_EMULATOR_HOST"), "Start the Storage emulator")
    def test_bucket_photos_follow_recipe_permissions_and_copy_independence(self):
        with patch.dict("os.environ", {
            "FAMILY_TIN_FIREBASE_PROJECT": "demo-family-tin",
            "FAMILY_TIN_PHOTO_BUCKET": "demo-family-tin.appspot.com",
            "FAMILY_TIN_NAMESPACE": f"test-{uuid4().hex}",
        }):
            self.app = self.load_app()
        self.owner = self.register("owner")
        self.guest = self.register("guest")
        self.other = self.register("other")
        content = b"\x89PNG\r\n\x1a\nfixture photo"
        recipe = self.add_recipe(self.owner, 1, "Cake", photos=(io.BytesIO(content), "cake.png"))
        self.assertEqual(self.guest.get("/photo/1").status_code, 404)
        self.invite_guest(1)
        self.assertEqual(self.guest.get("/photo/1").data, content)
        private = self.add_recipe(self.owner, 1, "Secret Cake", shush="on",
                                  photos=(io.BytesIO(content), "secret.png"))
        self.assertEqual(self.guest.get(private).status_code, 404)
        self.assertEqual(self.guest.get("/photo/2").status_code, 404)
        self.assertEqual(self.post(self.guest, f"{recipe}/copy").status_code, 302)
        self.assertEqual(self.post(self.owner, f"{recipe}/edit", name="Cake", remove_photo="1").location, recipe)
        self.assertEqual(self.owner.get("/photo/1").status_code, 404)
        self.assertEqual(self.guest.get("/photo/3").data, content)
        self.assertEqual(self.other.get("/photo/3").status_code, 404)
        with closing(sqlite3.connect(self.database_path)) as connection:
            self.assertEqual(connection.execute("SELECT length(data) FROM photos").fetchall(), [(0,), (0,)])

    @unittest.skipUnless(
        os.environ.get("FIRESTORE_EMULATOR_HOST") and os.environ.get("STORAGE_EMULATOR_HOST"),
        "Start the Firestore and Storage emulators",
    )
    def test_runtime_import_preserves_recipe_permissions_and_keys(self):
        from firestore_rehearsal import rehearse_runtime_import
        from firestore_store import FirestoreStore
        from recipe_permissions import recipe_permissions

        public = self.add_recipe(self.owner, 1, "Shareable Cake")
        private = self.add_recipe(self.owner, 1, "Private Pie", shush="on")
        self.invite_guest(1)
        family_id = 4
        self.post(self.owner, "/settings/family", name="Family Tin")
        self.invite_guest(family_id)
        contribution = self.add_recipe(self.guest, family_id, "Family Bread")
        copy = self.post(self.guest, f"{public}/copy").location
        content = b"\x89PNG\r\n\x1a\nprivate photo fixture"
        with closing(sqlite3.connect(self.database_path)) as connection, connection:
            photo_id = connection.execute(
                "INSERT INTO photos(recipe,mime,data) VALUES(?,?,?)",
                (int(private.rsplit("/", 1)[1]), "image/png", content),
            ).lastrowid

        backend = rehearse_runtime_import(self.database_path)
        cloud = FirestoreStore(backend)
        self.assertTrue(backend.root.get().to_dict()["import_complete"])
        for user_id, client in enumerate((self.owner, self.guest, self.other), 1):
            for path in (public, private, contribution, copy):
                recipe_id = int(path.rsplit("/", 1)[1])
                recipe = cloud.find("recipes", id=recipe_id)[0]
                tin = cloud.find("tins", id=recipe["tin"])[0]
                key = {"tin": tin["id"], "user": user_id}
                can_read, can_edit = recipe_permissions(
                    recipe, tin, user_id, member=bool(cloud.find("members", **key)),
                    guest=bool(cloud.find("shares", **key)),
                )
                with self.subTest(user=user_id, recipe=recipe_id):
                    self.assertEqual(can_read, client.get(path).status_code == 200)
                    self.assertEqual(can_edit, client.get(f"{path}/edit").status_code == 200)
        photo = cloud.find("photos", id=photo_id)[0]
        self.assertEqual(cloud.photo_data(photo), content)

    @unittest.skipUnless(os.environ.get("FIRESTORE_EMULATOR_HOST"), "Firestore emulator is not running")
    def test_firestore_round_trip_for_sharing_workflows(self):
        from firestore_rehearsal import TABLE_KEYS, copy_fixture, document_key

        self.test_personal_sharing_keeps_shush_recipes_private()
        self.test_copy_can_be_edited_without_changing_original()
        self.test_family_recipes_stay_after_ownership_transfer_and_departure()
        self.test_guided_recipe_saves_custom_ingredients_for_its_author()
        data = b"\x89PNG\r\n\x1a\n" + bytes(1024 * 1024)
        recipe = self.add_recipe(self.guest, 4, "Recipe with photo")
        recipe_id = int(recipe.rsplit("/", 1)[1])
        with closing(sqlite3.connect(self.database_path)) as connection, connection:
            photo_id = connection.execute(
                "INSERT INTO photos(recipe,mime,data) VALUES(?,?,?)",
                (recipe_id, "image/png", data),
            ).lastrowid
        self.assertEqual(self.guest.get(f"/photo/{photo_id}").data, data)
        self.assertEqual(self.post(self.guest, f"{recipe}/favorite").status_code, 302)
        self.assertEqual(self.post(
            self.owner, "/settings/tin/1/invite", email="other@example.com",
        ).status_code, 302)

        run = copy_fixture(self.database_path)
        counts = run.get().to_dict()["counts"]
        with closing(sqlite3.connect(self.database_path)) as connection:
            connection.row_factory = sqlite3.Row
            for table, keys in TABLE_KEYS.items():
                with self.subTest(table=table):
                    snapshots = list(run.collection(table).stream())
                    rows = connection.execute(f"SELECT * FROM {table}").fetchall()
                    self.assertEqual(len(snapshots), len(rows))
                    self.assertEqual(counts[table], len(rows))
                    documents = {snapshot.id: snapshot for snapshot in snapshots}
                    for row in rows:
                        key = document_key(row, keys)
                        snapshot = documents[key]
                        record = snapshot.to_dict()
                        if table == "photos":
                            chunks = snapshot.reference.collection("chunks")
                            record["data"] = b"".join(
                                chunks.document(str(index)).get().to_dict()["data"]
                                for index in range(record.pop("chunks"))
                            )
                        self.assertEqual(record, dict(row))
