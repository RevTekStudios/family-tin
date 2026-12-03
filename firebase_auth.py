import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener


class AuthError(Exception):
    pass


class FirebaseAuth:
    def __init__(self, api_key, host=None):
        if not api_key:
            raise RuntimeError("Set FAMILY_TIN_FIREBASE_API_KEY for live Firebase Authentication.")
        self.base_url = "https://identitytoolkit.googleapis.com/v1"
        self.api_query = urlencode({"key": api_key})
        if host is not None:
            self.base_url = self.emulator_url(host)
        self.http = build_opener(ProxyHandler({}))

    @staticmethod
    def emulator_url(host):
        if not re.fullmatch(r"127\.0\.0\.1:[1-9][0-9]{0,4}", host):
            raise RuntimeError("Firebase Auth requires a local emulator at 127.0.0.1.")
        return f"http://{host}/identitytoolkit.googleapis.com/v1"

    def request(self, action, **payload):
        request = Request(
            f"{self.base_url}/accounts:{action}?{self.api_query}",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with self.http.open(request, timeout=5) as response:
                return json.load(response)
        except HTTPError as error:
            with error:
                if error.code >= 500:
                    raise AuthError("UNAVAILABLE") from None
                message = json.load(error)["error"]["message"]
                raise AuthError(message.split(" ", 1)[0]) from None
        except (URLError, TimeoutError):
            raise AuthError("UNAVAILABLE") from None

    def sign_in(self, email, password):
        return self.request("signInWithPassword", email=email, password=password, returnSecureToken=True)

    def sign_up(self, email, password):
        try:
            return self.request("signUp", email=email, password=password, returnSecureToken=True)
        except AuthError as error:
            if str(error) != "EMAIL_EXISTS":
                raise
            # A prior registration may have created the Firebase user before
            # the app finished creating its profile. Require the same credentials.
            return self.sign_in(email, password)

    def email_verified(self, account):
        user = self.lookup(account["idToken"])
        return user.get("emailVerified", False)

    def lookup(self, token):
        users = self.request("lookup", idToken=token).get("users", [])
        if len(users) != 1:
            raise AuthError("INVALID_ID_TOKEN")
        return users[0]

    def send_verification(self, account):
        self.request("sendOobCode", requestType="VERIFY_EMAIL", idToken=account["idToken"])

    def generate_password_reset_link(self, email, project):
        from google.auth import default
        from google.auth.exceptions import GoogleAuthError
        from google.auth.transport.requests import AuthorizedSession
        from requests import RequestException

        try:
            credentials, _ = default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
            with AuthorizedSession(credentials) as client:
                response = client.post(
                    f"https://identitytoolkit.googleapis.com/v1/projects/{project}/accounts:sendOobCode",
                    json={"requestType": "PASSWORD_RESET", "email": email,
                          "returnOobLink": True, "continueUrl": "https://familytin.revtekstudios.app/login"},
                    timeout=5,
                )
            result = response.json()
            if not response.ok:
                code = result.get("error", {}).get("message", "").split(" ", 1)[0]
                raise AuthError("EMAIL_NOT_FOUND" if code == "EMAIL_NOT_FOUND" else "UNAVAILABLE")
            if not result.get("oobLink"):
                raise AuthError("UNAVAILABLE")
            return result["oobLink"]
        except (GoogleAuthError, RequestException, ValueError):
            raise AuthError("UNAVAILABLE") from None

    def send_password_reset(self, email):
        self.request("sendOobCode", requestType="PASSWORD_RESET", email=email)


class FirebaseAuthEmulator(FirebaseAuth):
    def __init__(self, host):
        super().__init__("demo-family-tin", host)
