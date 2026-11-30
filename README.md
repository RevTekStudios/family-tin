# The Family Tin

Family Tin is a private recipe box for families. Save your own recipes, invite relatives to contribute to a shared Family Tin, and organize recipes you can access into personal collections. The app runs in a browser and can be installed as a web app on supported devices.

[Open the family pilot](https://family-tin-staging-7usojknf3a-uc.a.run.app)

The hosted app uses Firebase Authentication and durable database snapshots. The pilot URL and its QR code can stay in use until a custom domain is ready.

## Use the app

1. Create an account or sign in. The hosted app supports email and Google. Verify your email if prompted.
2. Choose **Add Recipe**. Use **Manual entry** to type the recipe directly, or **Guided entry** to enter ingredients one at a time and draft editable directions. You can attach a photo of an original recipe card.
3. For a shared recipe box, open **Family Tins → + New Family Tin**. Open the tin, choose **Invite family**, enter the recipient's email, and send them the generated link. Existing users can also accept in **Settings → Invitations**.
4. Use **Collections → + New Collection → + Add Existing Recipe** to group recipes you have saved or can access. Use **Save a copy** on a shared recipe to make an independently editable version in your personal tin.

Members can add recipes and invite relatives to the Family Tin. Recipe authors can edit their contributions. The tin owner manages membership and ownership in Settings. **Shush** hides a recipe and its photos from other users. Copies and prints already made by others remain separate.

In **Settings → Appearance**, choose Cranberry, Blue, or Green. **Settings → Install Family Tin** opens the browser's install prompt when available. On iPhone and iPad, use Safari's **Share → Add to Home Screen**.

## Run locally on Windows

Prerequisites are Git and Python 3.10 or newer. From PowerShell:

```powershell
git clone https://github.com/RevTekStudios/family-tin.git
cd family-tin
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000) and create a local account. The default local mode uses SQLite and local email/password credentials. Local accounts and data are independent of the hosted Firebase project. The database and session key are stored under the ignored `instance/` folder. Keep that folder when updating the app.

If you downloaded a ZIP from GitHub, extract it to a folder of your choice and open that folder in VS Code. Skip the clone and change-directory commands, then run the remaining commands from the folder containing app.py.

## Run the tests

Run the SQLite and Flask tests from the project root:

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

For the full Firebase emulator suite, install Node.js, npm, and Java 21 or newer, then run:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-firestore.txt
$env:npm_config_cache = Join-Path $PWD '.venv/npm-cache'
$env:FIREBASE_EMULATORS_PATH = Join-Path $PWD '.venv/firebase-emulators'
npx.cmd --yes firebase-tools@15.37.0 emulators:exec --only auth,firestore,storage --project demo-family-tin --config firebase.emulator.json ".venv\Scripts\python.exe -B -m unittest discover -s tests -v"
```

The tests use synthetic accounts, disposable SQLite files, and the local `demo-family-tin` emulators. They cover sharing, Shush privacy, invitations, ownership transfer, independent copies, collections, photo access, and account preferences.

### Try Firebase Auth locally

Start the Auth emulator with `npx.cmd --yes firebase-tools@15.37.0 emulators:start --only auth --project demo-family-tin --config firebase.emulator.json`. In a second terminal, run:

```powershell
$env:FAMILY_TIN_AUTH = 'firebase-emulator'
$env:FIREBASE_AUTH_EMULATOR_HOST = '127.0.0.1:9099'
$env:FAMILY_TIN_DATA = Join-Path $PWD '.venv/auth-demo-data'
.\.venv\Scripts\python.exe app.py
```

Create a demo account and use the verification link printed by the emulator. Use a fresh terminal to return to the default SQLite login. In the hosted app, phone sign-in requires the Firebase Phone provider and an allowed SMS region. A user signs in with verified email or Google first, then links a number in Settings.

## Storage and deployment

- **Authentication** uses Firebase in the hosted app. The server associates a Firebase UID with the Family Tin profile used by the app.
- **App records** such as recipes, tins, memberships, invitations, and collections use SQLite for queries and access checks. In durable mode, committed SQLite snapshots are stored as private Firebase Storage objects. A Firestore transaction advances the pointer to the latest version and records its checksum. Stale writes are rejected so a competing save cannot overwrite newer data.
- **Recipe photos** are stored as separate private bucket objects in durable mode. Flask checks the recipe's permissions before serving a photo. Existing inline SQLite photos remain readable.
- **Appearance preferences** can be persisted by Firebase UID using the optional Firestore setting.

The Cloud Run image uses Gunicorn and exposes `/api/health`, which reports the configured storage mode. For hosted Firebase Auth, supply `FAMILY_TIN_AUTH=firebase` and `FAMILY_TIN_FIREBASE_API_KEY` from the project's Firebase web app config. Authorize the HTTPS host in Firebase Authentication. Use `FAMILY_TIN_DURABLE_STORAGE=1`, `FAMILY_TIN_PHOTO_BUCKET=family-tin.firebasestorage.app`, and a stable `FAMILY_TIN_NAMESPACE` to select the hosted data. Keep browser access to private storage denied and use the Cloud Run runtime identity for server access. Use a separate `FAMILY_TIN_DATA` directory for Firebase modes.

This snapshot backend is intended for a small family group. Each committed change writes a new snapshot. Keep the active namespace and Firebase project the same across redeploys and domain changes. Take care when changing schema or pruning snapshots, since the current Firestore pointer refers to a specific immutable object.

The Cloud Run and Docker upload allowlists exclude local databases, credentials, and test files. The pilot URL can be replaced with a custom domain later while continuing to use the same Firebase project and stored data.
