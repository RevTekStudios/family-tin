import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from contextlib import closing
from functools import wraps
from pathlib import Path
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from flask import (Flask, Response, abort, flash, g, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from firebase_auth import AuthError, FirebaseAuth, FirebaseAuthEmulator
from durable_sqlite import ConcurrentSave, DurableSQLite, DurableStorageError
from firestore_store import FirestoreBackend, FirestoreStore
from photo_store import PhotoBucket, PhotoStoreError
from recipe_permissions import recipe_permissions
from sqlite_store import SQLiteStore

app = Flask(__name__)
THEMES = {
    "cranberry": ("Cranberry", "#853d4a"),
    "blue": ("Blue", "#315a80"),
    "green": ("Green", "#456a42"),
}
data_dir = Path(os.environ.get("FAMILY_TIN_DATA", Path(__file__).parent / "instance"))
photo_bucket = None
if bucket_name := os.environ.get("FAMILY_TIN_PHOTO_BUCKET"):
    if not os.environ.get("FAMILY_TIN_DATA") or data_dir.resolve().is_relative_to(
        Path(__file__).resolve().with_name("instance").resolve()
    ):
        raise RuntimeError("Use a separate FAMILY_TIN_DATA directory for bucket-backed photos.")
    photo_bucket = PhotoBucket(
        os.environ.get("FAMILY_TIN_FIREBASE_PROJECT", "family-tin"),
        bucket_name,
        os.environ.get("FAMILY_TIN_NAMESPACE", "staging"),
    )
firebase_auth = None
auth_mode = os.environ.get("FAMILY_TIN_AUTH", "sqlite")
cloud_preferences = None
if os.environ.get("FAMILY_TIN_FIRESTORE_PREFERENCES") == "1":
    if auth_mode not in {"firebase", "firebase-emulator"}:
        raise RuntimeError("Firestore preferences require a Firebase identity.")
    cloud_preferences = FirestoreBackend(
        os.environ.get("FAMILY_TIN_FIREBASE_PROJECT", "family-tin"),
        os.environ.get("FAMILY_TIN_NAMESPACE", "staging"),
        os.environ.get("FAMILY_TIN_PHOTO_BUCKET", "family-tin.firebasestorage.app"),
    )
if auth_mode not in {"sqlite", "firebase", "firebase-emulator"}:
    raise RuntimeError("Unknown FAMILY_TIN_AUTH mode.")
if os.environ.get("K_SERVICE") and auth_mode != "firebase":
    raise RuntimeError("Cloud Run staging requires live Firebase Authentication.")
if auth_mode != "sqlite":
    instance = Path(__file__).resolve().with_name("instance").resolve()
    if not os.environ.get("FAMILY_TIN_DATA") or data_dir.resolve().is_relative_to(instance):
        raise RuntimeError("Use a separate FAMILY_TIN_DATA directory for Firebase Authentication.")
if auth_mode == "firebase-emulator":
    firebase_auth = FirebaseAuthEmulator(os.environ.get("FIREBASE_AUTH_EMULATOR_HOST", ""))
elif auth_mode == "firebase":
    api_key = os.environ.get("FAMILY_TIN_FIREBASE_API_KEY", "")
    firebase_auth = FirebaseAuth(api_key)
    app.config["GOOGLE_SIGN_IN"] = {
        "apiKey": api_key,
        "authDomain": "family-tin.firebaseapp.com",
        "projectId": "family-tin",
    }
data_dir.mkdir(parents=True, exist_ok=True)
schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
database_path = data_dir / "family-tin.sqlite3"
durable_database = None
if os.environ.get("FAMILY_TIN_DURABLE_STORAGE") == "1":
    if not firebase_auth or not photo_bucket:
        raise RuntimeError("Durable storage requires Firebase Auth and a configured private bucket.")
    durable_database = DurableSQLite(FirestoreBackend(
        os.environ.get("FAMILY_TIN_FIREBASE_PROJECT", "family-tin"),
        os.environ.get("FAMILY_TIN_NAMESPACE", "staging"),
        bucket_name,
    ), schema)
    durable_database.initialize()
    secret_key = durable_database.session_key()
else:
    key_file = data_dir / "session.key"
    if not key_file.exists():
        try:
            with key_file.open("x") as handle:
                handle.write(secrets.token_hex(32))
        except FileExistsError:
            pass
    secret_key = key_file.read_text().strip()
    with closing(sqlite3.connect(database_path)) as database:
        database.executescript(schema)
app.config.update(
    SECRET_KEY=secret_key,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=bool(os.environ.get("K_SERVICE")) or os.environ.get("FAMILY_TIN_HTTPS") == "1",
    MAX_CONTENT_LENGTH=18 * 1024 * 1024,
    PERMANENT_SESSION_LIFETIME=30 * 24 * 3600,
)
def db():
    if "db" not in g:
        g.db = durable_database.connect() if durable_database else sqlite3.connect(database_path)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def one(sql, *args):
    return db().execute(sql, args).fetchone()


def store():
    return SQLiteStore(db())


def rows(table, **where):
    return store().find(table, **where)


def row(table, **where):
    return next(iter(rows(table, **where)), None)


def firebase_profile(uid):
    identity = row("firebase_identities", uid=uid)
    return row("users", id=identity["user"]) if identity else None


def user_theme(user_id, identity):
    if cloud_preferences and identity:
        from google.api_core.exceptions import GoogleAPIError

        try:
            preferences = FirestoreStore(cloud_preferences).find("preferences", uid=identity["uid"])
        except GoogleAPIError:
            app.logger.warning("Could not load Firestore theme preferences.")
            preferences = []
        if preferences:
            return preferences[0]["theme"]
    preference = row("user_themes", user=user_id)
    return preference["theme"] if preference else "cranberry"


@app.teardown_appcontext
def close_db(error):
    connection = g.pop("db", None)
    if connection:
        connection.close()


@app.context_processor
def template_context():
    user = g.get("user")
    theme = user["theme"] if user else "cranberry"
    return {
        "tin_opening": bool(user and session.pop("opened", False)),
        "firebase_auth_available": firebase_auth is not None,
        "theme": theme,
        "theme_color": THEMES[theme][1],
    }


@app.before_request
def load_user():
    if request.endpoint in {"static", "health", "privacy_policy", "terms_of_service", "account_deletion_request"}:
        return
    if request.method == "POST":
        token = session.get("csrf")
        supplied = request.form.get("csrf", "")
        if not token or not hmac.compare_digest(token, supplied):
            abort(400, "This form expired. Reload the page and try again.")
    session.setdefault("csrf", secrets.token_hex(24))
    if request.method == "POST" and request.endpoint != "forgot_password" and not (
        firebase_auth and request.endpoint in {"login", "register", "google_login", "phone_login"}
    ):
        db().execute("BEGIN IMMEDIATE")
    g.user = None
    user_id = session.get("user")
    if user_id is not None:
        profile = row("users", id=user_id)
        identity = row("firebase_identities", user=user_id)
        if profile and bool(identity) == bool(firebase_auth):
            g.user = {"id": profile["id"], "email": profile["email"], "nickname": profile["nickname"],
                      "firebase_uid": identity["uid"] if identity else None,
                      "theme": user_theme(user_id, identity)}


@app.after_request
def protect_responses(response):
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    policy = "default-src 'self'; style-src 'self'; img-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    if app.config.get("GOOGLE_SIGN_IN") and request.endpoint in {"login", "register", "settings"}:
        recaptcha = " https://www.google.com https://www.recaptcha.net" if request.endpoint != "register" else ""
        enterprise = " https://recaptchaenterprise.googleapis.com" if recaptcha else ""
        policy += (f"; script-src 'self' https://www.gstatic.com https://apis.google.com{recaptcha}"
                   f"; connect-src 'self' https://identitytoolkit.googleapis.com https://securetoken.googleapis.com{recaptcha}{enterprise}"
                   f"; frame-src https://family-tin.firebaseapp.com{recaptcha}")
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"
    response.headers["Content-Security-Policy"] = policy
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def signed_in(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not g.user:
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def value(field, limit):
    result = request.form.get(field, "").strip()
    if len(result) > limit:
        abort(400, f"{field.replace('_', ' ').capitalize()} is too long.")
    return result


def email_address():
    email = value("email", 254).lower()
    if email.count("@") != 1 or not all(email.split("@")) or any(c.isspace() for c in email):
        abort(400, "Enter a valid email address.")
    return email


def start_session(user_id, remember=False):
    pending = session.get("invite")
    session.clear()
    session.update(user=user_id, csrf=secrets.token_hex(24), opened=True)
    session.permanent = remember
    return redirect(url_for("invite", token=pending) if pending else url_for("home"))


def firebase_login(email, password):
    if 0 < len(password) <= 256:
        try:
            account = firebase_auth.sign_in(email, password)
            user = firebase_profile(account["localId"])
            if user and user["email"] != account["email"]:
                user = None
            if user and firebase_auth.email_verified(account):
                return start_session(user["id"], "remember" in request.form)
            if durable_database and not user and not row("users", email=email) and firebase_auth.email_verified(account):
                db().execute("BEGIN IMMEDIATE")
                nickname = (account.get("displayName") or "").strip()[:60] or "Family Member"
                user_id = create_profile(email, nickname, "")
                store().put("firebase_identities", uid=account["localId"], user=user_id)
                store().commit()
                return start_session(user_id, "remember" in request.form)
            if user:
                firebase_auth.send_verification(account)
                flash("Verify your email before signing in. We sent a verification link.")
                return None
        except AuthError as error:
            if str(error) == "UNAVAILABLE":
                flash("Sign-in is temporarily unavailable. Try again.")
                return None
    flash("Check your email and password.")
    return None


def create_profile(email, nickname, password):
    user_id = store().put("users", email=email, nickname=nickname, password=password)
    store().put("tins", owner=user_id, name=f"{nickname}'s Tin", kind="personal")
    return user_id


def firebase_register(email, nickname, password):
    try:
        account = firebase_auth.sign_up(email, password)
    except AuthError as error:
        flash("Registration is temporarily unavailable." if str(error) == "UNAVAILABLE"
              else "Could not create that account. Check your email and password.")
        return None
    db().execute("BEGIN IMMEDIATE")
    if row("users", email=email):
        flash("That email already has an account. Sign in to continue.")
        return None
    user_id = create_profile(email, nickname, "")
    store().put("firebase_identities", uid=account["localId"], user=user_id)
    store().commit()
    try:
        firebase_auth.send_verification(account)
        flash("Account created. Verify your email before signing in.")
    except AuthError:
        flash("Account created. Try signing in to request a verification link.")
    return redirect(url_for("login"))


@app.post("/login/google")
def google_login():
    if not app.config.get("GOOGLE_SIGN_IN"):
        abort(404)
    if g.user:
        return redirect(url_for("home"))
    token = value("id_token", 8192)
    if not token:
        return redirect(url_for("login"))
    try:
        account = firebase_auth.lookup(token)
    except AuthError:
        flash("Google sign-in could not be completed. Try again.")
        return redirect(url_for("login"))
    email = account.get("email", "").strip().lower()
    providers = {provider["providerId"] for provider in account.get("providerUserInfo", [])}
    if not email or not account.get("emailVerified") or account.get("disabled") or "google.com" not in providers:
        flash("Use a verified Google account to sign in.")
        return redirect(url_for("login"))

    db().execute("BEGIN IMMEDIATE")
    user = firebase_profile(account["localId"])
    if user and user["email"] == email:
        return start_session(user["id"])
    if user or row("users", email=email):
        flash("This sign-in does not match the existing Family Tin profile.")
        return redirect(url_for("login"))
    nickname = (account.get("displayName") or "").strip()[:60] or "Family Member"
    user_id = create_profile(email, nickname, "")
    store().put("firebase_identities", uid=account["localId"], user=user_id)
    store().commit()
    return start_session(user_id)


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("home"))
    if request.method == "POST":
        email = email_address()
        password = request.form.get("password", "")
        if firebase_auth:
            response = firebase_login(email, password)
            if response is not None:
                return response
        else:
            user = row("users", email=email)
            if user and len(password) <= 256 and check_password_hash(user["password"], password):
                return start_session(user["id"], "remember" in request.form)
            flash("Check your email and password.")
    return render_template("auth.html", register=False)


@app.post("/login/phone")
def phone_login():
    if not app.config.get("GOOGLE_SIGN_IN"):
        abort(404)
    if g.user:
        return redirect(url_for("home"))
    token = value("id_token", 8192)
    if not token:
        return redirect(url_for("login"))
    try:
        account = firebase_auth.lookup(token)
    except AuthError:
        flash("Phone sign-in could not be completed. Try again.")
        return redirect(url_for("login"))
    user = None
    if account.get("phoneNumber") and account.get("emailVerified") and not account.get("disabled"):
        user = firebase_profile(account["localId"])
        if user and user["email"] != account.get("email"):
            user = None
    if not user:
        flash("Sign in with email or Google first, then link your phone in Settings.")
        return redirect(url_for("login"))
    return start_session(user["id"])


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("home"))
    if request.method == "POST":
        email = email_address()
        nickname = value("nickname", 60)
        password = request.form.get("password", "")
        if not nickname or not 8 <= len(password) <= 256:
            flash("Enter a nickname and a password of 8–256 characters.")
        elif row("users", email=email):
            flash("That email already has an account. Sign in to continue.")
        elif firebase_auth:
            response = firebase_register(email, nickname, password)
            if response is not None:
                return response
        else:
            user_id = create_profile(email, nickname, generate_password_hash(password))
            store().commit()
            return start_session(user_id, "remember" in request.form)
    return render_template("auth.html", register=True)


@app.post("/logout")
@signed_in
def logout():
    pending = session.get("invite") if request.form.get("continue_invite") == "1" else None
    session.clear()
    if pending:
        session["invite"] = pending
    return redirect(url_for("login"))


def send_resend_email(key, sender, recipient, subject, message, idempotency_key):
    delivery_request = Request("https://api.resend.com/emails", data=json.dumps({
        "from": f"The Family Tin <{sender}@revtekstudios.app>",
        "to": [recipient],
        "subject": subject,
        "text": message,
    }).encode(), headers={
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "Idempotency-Key": idempotency_key,
        "User-Agent": "FamilyTin/1.0",
    }, method="POST")
    with urlopen(delivery_request, timeout=5) as delivery:
        if not 200 <= delivery.status < 300:
            raise OSError("Email request rejected")


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if not firebase_auth:
        abort(404)
    if g.user:
        return redirect(url_for("home"))
    if request.method == "POST":
        email = email_address()
        email_key = os.environ.get("FAMILY_TIN_RESEND_API_KEY")
        project = os.environ.get("FAMILY_TIN_RESET_EMAIL_PROJECT")
        try:
            if email_key and project and auth_mode == "firebase":
                link = firebase_auth.generate_password_reset_link(email, project)
                send_resend_email(
                    email_key, "messages", email, "Reset your Family Tin password",
                    "We received a request to reset your Family Tin password.\n\n"
                    f"Choose a new password: {link}\n\n"
                    "If you didn't request this, you can ignore this message.",
                    hashlib.sha256(link.encode()).hexdigest(),
                )
            else:
                firebase_auth.send_password_reset(email)
        except (AuthError, OSError) as error:
            if str(error) != "EMAIL_NOT_FOUND":
                app.logger.warning("Password reset delivery could not be confirmed")
        flash("If your account can be reset, you’ll receive an email with a reset link. If you don’t see it, check your spam or junk folder.")
        return redirect(url_for("login"))
    return render_template("auth.html", reset_password=True)


def personal_tin():
    return one("SELECT * FROM tins WHERE kind='personal' AND owner=?", g.user["id"])


def tin_access(tin_id):
    tin = row("tins", id=tin_id)
    if not tin:
        return None
    user = g.user["id"]
    return {**tin, "member": user if row("members", tin=tin_id, user=user) else None,
            "guest": user if row("shares", tin=tin_id, user=user) else None}


def recipe_access(recipe_id):
    recipe = one("SELECT r.*, u.nickname FROM recipes r JOIN users u ON u.id=r.author WHERE r.id=?", recipe_id)
    if not recipe:
        abort(404)
    tin = tin_access(recipe["tin"])
    can_read, can_edit = recipe_permissions(
        recipe, tin, g.user["id"], member=bool(tin and tin["member"] is not None),
        guest=bool(tin and tin["guest"] is not None),
    )
    if not can_read:
        abort(404)
    return recipe, can_edit


def visible_recipes(user):
    owned = {tin["id"]: tin for tin in rows("tins", owner=user)}
    members = {record["tin"] for record in rows("members", user=user)}
    guests = {record["tin"] for record in rows("shares", user=user)}
    favorites = {record["recipe"] for record in rows("favorites", user=user)}
    result = []
    for tin_id in owned.keys() | members | guests:
        tin = owned.get(tin_id) or row("tins", id=tin_id)
        if not tin:
            continue
        for recipe in rows("recipes", tin=tin_id):
            can_read, _ = recipe_permissions(
                recipe, tin, user, member=tin_id in members, guest=tin_id in guests,
            )
            if can_read:
                result.append({**recipe, "tin_name": tin["name"], "favorite": recipe["id"] in favorites})
    return sorted(result, key=lambda recipe: (recipe.get("created_at", 0), recipe["id"]), reverse=True)


@app.get("/")
@signed_in
def home():
    user = g.user["id"]
    tab = request.args.get("tab", "all")
    invitations = pending_invitations()
    family_invitations = [invitation for invitation in invitations if invitation["kind"] == "family"]
    invite_flags = {"has_invites": bool(invitations), "has_family_invites": bool(family_invitations)}
    if tab == "collections":
        legacy_name = request.args.get("collection", "").strip()[:80]
        if legacy_name:
            legacy = one("SELECT id FROM collections WHERE owner=? AND name=?", user, legacy_name)
            if legacy:
                return redirect(url_for("collection_page", collection_id=legacy["id"]))
        collections = db().execute(
            "SELECT id,name FROM collections WHERE owner=? ORDER BY name", (user,),
        ).fetchall()
        return render_template("home.html", tab=tab, collections=collections,
                               **invite_flags)
    query = request.args.get("q", "").strip()[:200]
    source = request.args.get("source", type=int) if tab == "all" else None
    tins = db().execute(
        """SELECT * FROM tins
           WHERE owner=? OR id IN(SELECT tin FROM members WHERE user=?)
           OR id IN(SELECT tin FROM shares WHERE user=?) ORDER BY kind DESC, id""",
        (user, user, user),
    ).fetchall()
    family_tins = [tin for tin in tins if tin["kind"] == "family"]
    if tab == "family":
        member_tins = {item["tin"] for item in db().execute("SELECT tin FROM members WHERE user=?", (user,))}
        owner_members = {}
        for member in db().execute(
            """SELECT m.tin,u.id,u.nickname FROM members m
               JOIN tins t ON t.id=m.tin JOIN users u ON u.id=m.user
               WHERE t.kind='family' AND t.owner=? AND u.id<>t.owner
               ORDER BY u.nickname COLLATE NOCASE,u.id""", (user,),
        ):
            owner_members.setdefault(member["tin"], []).append(member)
        offers = {offer["tin"]: offer for offer in db().execute(
            """SELECT tr.tin,tr.recipient,u.nickname FROM transfers tr
               JOIN tins t ON t.id=tr.tin JOIN users u ON u.id=tr.recipient
               WHERE t.owner=? OR tr.recipient=?""", (user, user),
        )}
        return render_template("home.html", tab=tab, family_tins=family_tins, member_tins=member_tins,
                               owner_members=owner_members, offers=offers,
                               family_invitations=family_invitations, **invite_flags)
    recipes = visible_recipes(user)
    if source is not None:
        recipes = [r for r in recipes if r["tin"] == source]
    recipes = [r for r in recipes if (tab != "favorites" or r["favorite"])
               and query.casefold() in " ".join(r[k] for k in ("name", "origin", "ingredients", "collection")).casefold()]
    selected = next((tin for tin in tins if tin["id"] == source), None)
    family_tin = selected if selected and selected["kind"] == "family" else None
    family_roster = []
    family_pending = []
    if family_tin:
        family_roster = db().execute(
            """SELECT u.nickname, u.id=t.owner AS is_owner
               FROM tins t JOIN users u ON u.id=t.owner OR u.id IN(SELECT user FROM members WHERE tin=t.id)
               WHERE t.id=? AND (t.owner=? OR EXISTS(SELECT 1 FROM members WHERE tin=t.id AND user=?))
               ORDER BY is_owner DESC, u.nickname COLLATE NOCASE, u.id""",
            (family_tin["id"], user, user),
        ).fetchall()
        if family_roster:
            family_pending = db().execute(
                """SELECT i.email, MAX(i.token) AS token FROM invites i
                   LEFT JOIN invite_senders s ON s.token=i.token
                   WHERE i.tin=? AND i.expires>=? AND (?=? OR s.user=?)
                   GROUP BY i.email ORDER BY i.email COLLATE NOCASE""",
                (family_tin["id"], int(time.time()), family_tin["owner"], user, user),
            ).fetchall()
    return render_template("home.html", recipes=recipes, tins=tins, query=query, tab=tab,
                           source=source, family_tin=family_tin, family_roster=family_roster,
                           family_pending=family_pending, **invite_flags,
                           invite_link=session.pop("invite_link", None) if family_tin else None,
                           invite_delivery=session.pop("invite_delivery", None) if family_tin else None)


@app.post("/collections/new")
@signed_in
def new_collection():
    name = value("name", 80)
    if not name:
        flash("Enter a collection name.")
        return redirect(url_for("home", tab="collections"))
    user = g.user["id"]
    db().execute("INSERT OR IGNORE INTO collections(owner,name) VALUES(?,?)", (user, name))
    collection = one("SELECT id FROM collections WHERE owner=? AND name=?", user, name)
    db().commit()
    return redirect(url_for("collection_page", collection_id=collection["id"]))


@app.route("/collections/<int:collection_id>", methods=["GET", "POST"])
@signed_in
def collection_page(collection_id):
    user = g.user["id"]
    collection = one("SELECT * FROM collections WHERE id=? AND owner=?", collection_id, user)
    if not collection:
        abort(404)
    if request.method == "POST":
        recipe_id = request.form.get("recipe", type=int)
        recipe_access(recipe_id)
        db().execute("INSERT OR IGNORE INTO collection_recipes(collection,recipe) VALUES(?,?)",
                     (collection_id, recipe_id))
        db().commit()
        return redirect(url_for("collection_page", collection_id=collection_id))
    included = {row["recipe"] for row in db().execute(
        "SELECT recipe FROM collection_recipes WHERE collection=?", (collection_id,),
    )}
    recipes = visible_recipes(user)
    return render_template("collection.html", collection=collection,
                           recipes=[recipe for recipe in recipes if recipe["id"] in included],
                           choices=sorted((recipe for recipe in recipes if recipe["id"] not in included),
                                          key=lambda recipe: recipe["name"].casefold()))


def recipe_form(collection=""):
    fields = {"name": 140, "origin": 120, "ingredients": 20000, "directions": 30000,
              "notes": 10000}
    values = tuple(value(field, limit) for field, limit in fields.items())
    if not values[0]:
        abort(400, "Enter a recipe name.")
    return (*values, collection, int("shush" in request.form))


def photo_uploads(recipe_id):
    uploads = []
    for upload in request.files.getlist("photos"):
        if not upload.filename:
            continue
        data = upload.read(8 * 1024 * 1024 + 1)
        if len(data) > 8 * 1024 * 1024:
            abort(400, "Each photo must be 8 MB or smaller.")
        if data.startswith(b"\xff\xd8\xff"):
            mime = "image/jpeg"
        elif data.startswith(b"\x89PNG\r\n\x1a\n"):
            mime = "image/png"
        elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
            mime = "image/webp"
        else:
            abort(400, "Choose JPG, PNG, or WebP photos.")
        uploads.append((mime, data))
    for mime, data in uploads:
        if photo_bucket:
            object_name = photo_bucket.upload(data, mime)
            photo_id = db().execute(
                "INSERT INTO photos(recipe,mime,data) VALUES(?,?,?)", (recipe_id, mime, b""),
            ).lastrowid
            db().execute("INSERT INTO photo_objects VALUES(?,?)", (photo_id, object_name))
        else:
            db().execute("INSERT INTO photos(recipe,mime,data) VALUES(?,?,?)", (recipe_id, mime, data))


def remember_ingredients(user):
    raw = value("remembered_ingredients", 20000)
    if not raw:
        return
    try:
        names = json.loads(raw)
    except (ValueError, RecursionError):
        abort(400, "Check the ingredients you want to remember.")
    if not isinstance(names, list) or len(names) > 100:
        abort(400, "Remember up to 100 ingredients per recipe.")
    entries = {}
    for name in names:
        if not isinstance(name, str) or len(name) > 120 or not name.strip() or not name.isprintable():
            abort(400, "Check the ingredients you want to remember.")
        name = " ".join(name.split())
        entries.setdefault(name.casefold(), name)
    db().executemany(
        "INSERT OR IGNORE INTO saved_ingredients(user,key,name) VALUES(?,?,?)",
        ((user, key, name) for key, name in entries.items()),
    )


@app.route("/recipe/new", methods=["GET", "POST"])
@signed_in
def new_recipe():
    user = g.user["id"]
    tins = db().execute(
        """SELECT * FROM tins WHERE owner=? OR id IN(SELECT tin FROM members WHERE user=?)
           ORDER BY kind DESC,id""", (user, user),
    ).fetchall()
    if request.method == "POST":
        tin_id = request.form.get("tin", type=int)
        if tin_id not in {t["id"] for t in tins}:
            abort(403)
        fields = recipe_form()
        recipe_id = db().execute(
            """INSERT INTO recipes(tin,author,name,origin,ingredients,directions,notes,collection,shush)
               VALUES(?,?,?,?,?,?,?,?,?)""", (tin_id, user, *fields),
        ).lastrowid
        photo_uploads(recipe_id)
        remember_ingredients(user)
        db().commit()
        return redirect(url_for("recipe_page", recipe_id=recipe_id))
    saved_ingredients = db().execute(
        "SELECT name FROM saved_ingredients WHERE user=? ORDER BY name COLLATE NOCASE", (user,),
    ).fetchall()
    selected_tin = request.args.get("tin", type=int)
    return render_template("recipe_form.html", recipe=None, tins=tins, selected_tin=selected_tin,
                           saved_ingredients=[row["name"] for row in saved_ingredients])


@app.route("/recipe/<int:recipe_id>/edit", methods=["GET", "POST"])
@signed_in
def edit_recipe(recipe_id):
    recipe, editable = recipe_access(recipe_id)
    if not editable:
        abort(403)
    if request.method == "POST":
        db().execute(
            """UPDATE recipes SET name=?,origin=?,ingredients=?,directions=?,notes=?,collection=?,shush=?
               WHERE id=?""", (*recipe_form(recipe["collection"]), recipe_id),
        )
        for photo in request.form.getlist("remove_photo", type=int):
            db().execute("DELETE FROM photos WHERE id=? AND recipe=?", (photo, recipe_id))
        photo_uploads(recipe_id)
        db().commit()
        return redirect(url_for("recipe_page", recipe_id=recipe_id))
    photos = db().execute("SELECT id FROM photos WHERE recipe=?", (recipe_id,)).fetchall()
    return render_template("recipe_form.html", recipe=recipe, photos=photos)


@app.get("/recipe/<int:recipe_id>")
@signed_in
def recipe_page(recipe_id):
    recipe, editable = recipe_access(recipe_id)
    photos = db().execute("SELECT id FROM photos WHERE recipe=? ORDER BY id", (recipe_id,)).fetchall()
    return render_template("recipe.html", recipe=recipe, editable=editable, photos=photos)


@app.get("/photo/<int:photo_id>")
@signed_in
def photo(photo_id):
    record = one(
        """SELECT p.recipe,p.mime,p.data,o.object_name FROM photos p
           LEFT JOIN photo_objects o ON o.photo=p.id WHERE p.id=?""", photo_id,
    )
    if not record:
        abort(404)
    recipe_access(record["recipe"])
    data = record["data"]
    if record["object_name"]:
        if not photo_bucket:
            abort(503, "Photo storage is temporarily unavailable.")
        data = photo_bucket.download(record["object_name"])
    return Response(data, mimetype=record["mime"])


@app.post("/recipe/<int:recipe_id>/copy")
@signed_in
def copy_recipe(recipe_id):
    recipe_access(recipe_id)
    copy_id = db().execute(
        """INSERT INTO recipes(tin,author,name,origin,ingredients,directions,notes,collection,shush)
           SELECT ?,?,name,origin,ingredients,directions,notes,collection,0 FROM recipes WHERE id=?""",
        (personal_tin()["id"], g.user["id"], recipe_id),
    ).lastrowid
    for photo_record in db().execute(
        """SELECT p.mime,p.data,o.object_name FROM photos p
           LEFT JOIN photo_objects o ON o.photo=p.id WHERE p.recipe=? ORDER BY p.id""", (recipe_id,),
    ).fetchall():
        photo_id = db().execute(
            "INSERT INTO photos(recipe,mime,data) VALUES(?,?,?)", (copy_id, photo_record["mime"], photo_record["data"]),
        ).lastrowid
        if photo_record["object_name"]:
            db().execute("INSERT INTO photo_objects VALUES(?,?)", (photo_id, photo_record["object_name"]))
    db().commit()
    flash(f"A separate copy was saved to {g.user['nickname']}'s Tin.")
    return redirect(url_for("recipe_page", recipe_id=copy_id))


@app.post("/recipe/<int:recipe_id>/favorite")
@signed_in
def favorite(recipe_id):
    recipe_access(recipe_id)
    args = (g.user["id"], recipe_id)
    if not db().execute("DELETE FROM favorites WHERE user=? AND recipe=?", args).rowcount:
        db().execute("INSERT INTO favorites(user,recipe) VALUES(?,?)", args)
    db().commit()
    return redirect(url_for("home"))


@app.get("/settings")
@signed_in
def settings():
    user = g.user["id"]
    owned = db().execute("SELECT * FROM tins WHERE owner=? AND kind='personal' ORDER BY id", (user,)).fetchall()
    contacts = {
        t["id"]: db().execute(
            """SELECT u.id,u.nickname,u.email FROM users u
               WHERE u.id IN(SELECT user FROM members WHERE tin=? UNION SELECT user FROM shares WHERE tin=?)
               AND u.id<>? ORDER BY u.nickname""", (t["id"], t["id"], user),
        ).fetchall() for t in owned
    }
    invitations = pending_invitations()
    return render_template("settings.html", owned=owned, contacts=contacts,
                           invitations=invitations, themes=THEMES,
                           invite_link=session.pop("invite_link", None),
                           invite_delivery=session.pop("invite_delivery", None))


@app.post("/settings/appearance")
@signed_in
def appearance():
    theme = request.form.get("theme")
    if theme not in THEMES:
        abort(400, "Choose a tin color.")
    if cloud_preferences:
        def save_preference(transaction):
            transaction.put("preferences", uid=g.user["firebase_uid"], theme=theme)
            transaction.commit()

        cloud_preferences.transaction(save_preference)
    else:
        store().put("user_themes", user=g.user["id"], theme=theme)
        store().commit()
    flash("Tin color saved.")
    return redirect(url_for("settings"))


@app.post("/settings/profile")
@signed_in
def profile():
    nickname = value("nickname", 60)
    if not nickname:
        abort(400, "Enter a nickname.")
    db().execute("UPDATE users SET nickname=? WHERE id=?", (nickname, g.user["id"]))
    db().execute("UPDATE tins SET name=? WHERE owner=? AND kind='personal'",
                 (f"{nickname}'s Tin", g.user["id"]))
    db().commit()
    flash("Nickname saved.")
    return redirect(url_for("settings"))


@app.post("/settings/family")
@signed_in
def create_family():
    name = value("name", 80)
    if not name:
        abort(400, "Enter a name for the Family Tin.")
    tin_id = db().execute(
        "INSERT INTO tins(owner,name,kind) VALUES(?,?,'family')", (g.user["id"], name),
    ).lastrowid
    db().commit()
    if request.form.get("return_to_tin") == "1":
        return redirect(url_for("home", source=tin_id))
    return redirect(url_for("settings"))


def owned_tin(tin_id):
    tin = tin_access(tin_id)
    if not tin or tin["owner"] != g.user["id"]:
        abort(403)
    return tin


@app.post("/settings/tin/<int:tin_id>/invite")
@signed_in
def create_invite(tin_id):
    tin = tin_access(tin_id)
    user = g.user["id"]
    if not tin or not (tin["owner"] == user or tin["kind"] == "family" and tin["member"] is not None):
        abort(403)
    email = email_address()
    if email == g.user["email"]:
        abort(400, "Enter the recipient’s email address.")
    channel = request.form.get("channel", "email")
    if channel not in ("email", "text"):
        abort(400, "Choose email or text.")
    destination = url_for("home", source=tin_id) if (
        tin["kind"] == "family" and request.form.get("return_to_tin") == "1"
    ) else url_for("settings")
    return send_invitation(tin_id, email, channel, destination)


@app.post("/settings/tin/<int:tin_id>/invite/<digest>/resend")
@signed_in
def resend_invite(tin_id, digest):
    tin = tin_access(tin_id)
    user = g.user["id"]
    if not tin or tin["kind"] != "family" or (tin["owner"] != user and tin["member"] is None):
        abort(403)
    invitation = one(
        """SELECT i.email FROM invites i LEFT JOIN invite_senders s ON s.token=i.token
           WHERE i.tin=? AND i.token=? AND i.expires>=? AND (?=? OR s.user=?)""",
        tin_id, digest, int(time.time()), tin["owner"], user, user,
    )
    destination = url_for("home", source=tin_id)
    if not invitation:
        flash("That invitation is no longer available to resend.")
        return redirect(destination)
    return send_invitation(tin_id, invitation["email"], "email", destination)


def send_invitation(tin_id, email, channel, destination):
    user = g.user["id"]
    email_key = os.environ.get("FAMILY_TIN_RESEND_API_KEY") if channel == "email" else None
    if email_key and one(
        """SELECT COUNT(*) AS recent FROM invites i JOIN invite_senders s ON s.token=i.token
           WHERE s.user=? AND i.expires>=?""",
        user, int(time.time()) + 7 * 86400 - 3600,
    )["recent"] >= 10:
        abort(429, "Too many invitations. Try again later.")
    token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(token.encode()).hexdigest()
    db().execute("INSERT INTO invites VALUES(?,?,?,?)", (digest, tin_id, email, int(time.time()) + 7 * 86400))
    db().execute("INSERT INTO invite_senders(token,user) VALUES(?,?)", (digest, user))
    db().commit()
    session["invite_link"] = url_for("invite", token=token, _external=True,
                                    _scheme="https" if app.config["SESSION_COOKIE_SECURE"] else None)
    message = ("You're invited to The Family Tin. Sign in or create an account using "
               f"{email} to join.\n\n{session['invite_link']}")
    if email_key:
        public_link = "https://familytin.revtekstudios.app" + url_for("invite", token=token)
        try:
            send_resend_email(email_key, "invite", email, "You're invited to The Family Tin",
                              message.replace(session["invite_link"], public_link), digest)
        except OSError:
            app.logger.warning("Resend did not confirm the Family Tin invitation")
            flash("Email sending couldn't be confirmed. The invitation is pending. You can share the link below.")
        else:
            session.pop("invite_link", None)
            session.pop("invite_delivery", None)
            flash("Invitation emailed. It will show as pending until they join.")
            return redirect(destination)
    if channel == "email":
        draft = "mailto:" + quote(email, safe="@") + "?" + urlencode({
            "subject": "You're invited to The Family Tin", "body": message,
        }, quote_via=quote)
    else:
        draft = "sms:?" + urlencode({"body": message}, quote_via=quote)
    session["invite_delivery"] = {"channel": channel, "draft": draft,
                                  "message": message if channel == "text" else ""}
    return redirect(destination)


def pending_invitations():
    return db().execute(
        """WITH ranked AS (
             SELECT i.token,i.tin,ROW_NUMBER() OVER(PARTITION BY i.tin ORDER BY i.expires DESC,i.token) AS rank
             FROM invites i WHERE i.email=? AND i.expires>=?
           )
           SELECT i.token,t.name,t.kind,u.nickname
           FROM ranked i JOIN tins t ON t.id=i.tin
           LEFT JOIN invite_senders s ON s.token=i.token
           JOIN users u ON u.id=COALESCE(s.user,t.owner) WHERE i.rank=1 ORDER BY t.name""",
        (g.user["email"], int(time.time())),
    ).fetchall()


@app.get("/settings/invitations/status")
@signed_in
def invitation_status():
    invitations = pending_invitations()
    return {"pending": bool(invitations),
            "family_pending": any(invitation["kind"] == "family" for invitation in invitations)}


def accept_invitation(invitation):
    if invitation["email"] != g.user["email"]:
        abort(403, "Sign in with the invited email address.")
    access_table = "members" if invitation["kind"] == "family" else "shares"
    db().execute(f"INSERT OR IGNORE INTO {access_table}(tin,user) VALUES(?,?)",
                 (invitation["tin"], g.user["id"]))
    db().execute("DELETE FROM invites WHERE tin=? AND email=?",
                 (invitation["tin"], g.user["email"]))
    db().commit()
    session.pop("invite", None)
    return redirect(url_for("home", source=invitation["tin"]))


@app.post("/settings/invitations/<digest>/accept")
@signed_in
def accept_inbox_invite(digest):
    invitation = one(
        """SELECT i.*,t.kind FROM invites i JOIN tins t ON t.id=i.tin
           WHERE i.token=? AND i.email=? AND i.expires>=?""",
        digest, g.user["email"], int(time.time()),
    )
    if not invitation:
        flash("That invitation is no longer available.")
        return redirect(url_for("settings"))
    return accept_invitation(invitation)


@app.route("/invite/<token>", methods=["GET", "POST"])
def invite(token):
    digest = hashlib.sha256(token.encode()).hexdigest()
    invitation = one(
        """SELECT i.*,t.name,t.kind,u.nickname FROM invites i JOIN tins t ON t.id=i.tin
           LEFT JOIN invite_senders s ON s.token=i.token
           JOIN users u ON u.id=COALESCE(s.user,t.owner) WHERE i.token=? AND i.expires>=?""", digest, int(time.time()),
    )
    if not invitation:
        abort(404, "This invitation has expired or already been used.")
    if request.method == "POST":
        if not g.user:
            session["invite"] = token
            return redirect(url_for("login"))
        return accept_invitation(invitation)
    if not g.user or g.user["email"] != invitation["email"]:
        session["invite"] = token
    return render_template("invite.html", invitation=invitation)


@app.post("/settings/tin/<int:tin_id>/remove/<int:user_id>")
@signed_in
def remove_access(tin_id, user_id):
    tin = owned_tin(tin_id)
    table = "members" if tin["kind"] == "family" else "shares"
    db().execute(f"DELETE FROM {table} WHERE tin=? AND user=?", (tin_id, user_id))
    db().execute(
        """DELETE FROM invites WHERE tin=? AND (email=(SELECT email FROM users WHERE id=?)
           OR token IN(SELECT token FROM invite_senders WHERE user=?))""", (tin_id, user_id, user_id),
    )
    db().execute("DELETE FROM transfers WHERE tin=? AND recipient=?", (tin_id, user_id))
    db().commit()
    if tin["kind"] == "family" and request.form.get("return_to_family") == "1":
        return redirect(url_for("home", tab="family"))
    return redirect(url_for("settings"))


@app.post("/settings/tin/<int:tin_id>/leave")
@signed_in
def leave(tin_id):
    tin = tin_access(tin_id)
    if not tin or tin["kind"] != "family" or tin["member"] is None or tin["owner"] == g.user["id"]:
        abort(403, "Only members can leave. Owners must transfer ownership first.")
    db().execute("DELETE FROM members WHERE tin=? AND user=?", (tin_id, g.user["id"]))
    db().execute("DELETE FROM invites WHERE tin=? AND token IN(SELECT token FROM invite_senders WHERE user=?)",
                 (tin_id, g.user["id"]))
    db().execute("DELETE FROM transfers WHERE tin=? AND recipient=?", (tin_id, g.user["id"]))
    db().commit()
    if request.form.get("return_to_family") == "1":
        flash(f"You left {tin['name']}.")
        return redirect(url_for("home", tab="family"))
    return redirect(url_for("settings"))


@app.post("/settings/tin/<int:tin_id>/transfer")
@signed_in
def transfer(tin_id):
    tin = owned_tin(tin_id)
    if tin["kind"] != "family":
        abort(403)
    recipient = request.form.get("recipient", type=int)
    if not one("SELECT 1 FROM members WHERE tin=? AND user=?", tin_id, recipient):
        abort(400, "Choose a current member.")
    db().execute("INSERT OR REPLACE INTO transfers(tin,recipient) VALUES(?,?)", (tin_id, recipient))
    db().commit()
    if request.form.get("return_to_family") == "1":
        return redirect(url_for("home", tab="family"))
    return redirect(url_for("settings"))


@app.post("/settings/tin/<int:tin_id>/accept")
@signed_in
def accept_transfer(tin_id):
    tin = tin_access(tin_id)
    user = g.user["id"]
    if not tin or tin["member"] is None or not one(
        "SELECT 1 FROM transfers WHERE tin=? AND recipient=?", tin_id, user,
    ):
        abort(403)
    db().execute("INSERT OR IGNORE INTO members(tin,user) VALUES(?,?)", (tin_id, tin["owner"]))
    db().execute("UPDATE tins SET owner=? WHERE id=?", (user, tin_id))
    db().execute("DELETE FROM transfers WHERE tin=?", (tin_id,))
    db().commit()
    if request.form.get("return_to_family") == "1":
        return redirect(url_for("home", tab="family"))
    return redirect(url_for("settings"))


@app.get("/privacy")
def privacy_policy():
    return app.send_static_file("privacy.html")


@app.get("/ToS")
def terms_of_service():
    return app.send_static_file("terms.html")


@app.get("/account-deletion")
def account_deletion_request():
    return app.send_static_file("account-deletion.html")


@app.get("/sw.js")
def service_worker():
    return app.send_static_file("sw.js")


@app.get("/api/health")
def health():
    return {"status": "ok", "storage": "durable" if durable_database else "sqlite"}


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(413)
@app.errorhandler(503)
def error_page(error):
    return render_template("error.html", error=error), error.code


@app.errorhandler(PhotoStoreError)
def photo_store_error(error):
    app.logger.warning("%s", error)
    return render_template("error.html", error={"name": "Photo storage unavailable",
                                               "description": "Try again in a moment."}), 503


@app.errorhandler(DurableStorageError)
def durable_storage_error(error):
    status = 409 if isinstance(error, ConcurrentSave) else 503
    return render_template("error.html", error={"name": "Save conflict" if status == 409 else "Storage unavailable",
                                               "description": str(error)}), status


if __name__ == "__main__":
    app.run()
