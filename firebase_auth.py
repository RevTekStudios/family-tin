import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener


class AuthError(Exception):
    pass


class FirebaseAuthEmulator:
    def __init__(self, host):
        if not re.fullmatch(r"127\.0\.0\.1:[1-9][0-9]{0,4}", host):
            raise RuntimeError("Firebase Auth requires a local emulator at 127.0.0.1.")
        self.base_url = f"http://{host}/identitytoolkit.googleapis.com/v1"
        self.http = build_opener(ProxyHandler({}))

    def request(self, action, **payload):
        request = Request(
            f"{self.base_url}/accounts:{action}?key=demo-family-tin",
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
        users = self.request("lookup", idToken=account["idToken"])["users"]
        return len(users) == 1 and users[0].get("emailVerified", False)

    def send_verification(self, account):
        self.request("sendOobCode", requestType="VERIFY_EMAIL", idToken=account["idToken"])
