# The Family Tin

Family Tin is a private recipe box for families. Save your own recipes, invite relatives to contribute to a shared Family Tin, and organize recipes you can access into personal collections. The app runs in a browser and can be installed as a web app on supported devices.

[Open the family pilot](https://family-tin-staging-7usojknf3a-uc.a.run.app)

> The current pilot uses temporary SQLite storage on Cloud Run. Use sample recipes until the durable storage cutover is complete. Firebase sign-in accounts and the app's recipe database have separate lifecycles.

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
git clone -b staging/cloud-run https://github.com/RevTekStudios/family-tin.git
cd family-tin
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000) and create a local account. The default local mode uses SQLite and local email/password credentials. Local accounts and data are independent of the hosted Firebase project. The database and session key are stored under the ignored `instance/` folder. Keep that folder when updating the app.

If you already have the repository open in VS Code, run the virtual environment, dependency, and app commands from the repository root.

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

Create a demo account and use the verification link printed by the emulator. Use a fresh terminal to return to the default SQLite login. On the hosted branch, phone sign-in requires the Firebase Phone provider and an allowed SMS region. A user signs in with verified email or Google first, then links a number in Settings.

## Storage and deployment

- **Authentication** uses Firebase in the hosted app. The server associates a Firebase UID with the Family Tin profile used by the app.
- **App records** such as recipes, tins, memberships, invitations, and collections currently use SQLite. The Firestore adapter and import rehearsal are tested locally. The live record cutover is pending.
- **Recipe photos** can use the private Firebase Storage bucket when configured. Flask checks the recipe's permissions before serving a photo. Existing SQLite photos remain readable.
- **Appearance preferences** can be persisted by Firebase UID using the optional Firestore setting.

The Cloud Run image uses Gunicorn and exposes `/api/health`. For hosted Firebase Auth, supply `FAMILY_TIN_AUTH=firebase` and `FAMILY_TIN_FIREBASE_API_KEY` from the project's Firebase web app config. Authorize the HTTPS host in Firebase Authentication. Optional settings are `FAMILY_TIN_PHOTO_BUCKET` for bucket-backed photos and `FAMILY_TIN_FIRESTORE_PREFERENCES=1` for Firestore themes. Keep browser access to private storage denied and use the Cloud Run runtime identity for server access. Use a separate `FAMILY_TIN_DATA` directory for Firebase modes.

The Cloud Run and Docker upload allowlists exclude local databases, credentials, and test files. The pilot URL can be replaced with a custom domain later while continuing to use the same Firebase project and stored data.
