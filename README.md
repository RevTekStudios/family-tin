# The Family Tin

A local test build of the installable family recipe web app. It uses Flask and SQLite.

## Run in VS Code on Windows

Open the Family Tin project folder in VS Code. Use Python 3.10 or later. In the integrated PowerShell terminal:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open http://127.0.0.1:5000 and choose **Create an account**. These commands use the virtual environment directly, so activating a PowerShell script is unnecessary. Data lives under the project's `instance` folder and survives server restarts.

## Try it with two accounts

1. Create an account and add a recipe. New recipes are shareable with people who already have access to the tin. To make a recipe visible just to you, check **Shush**.
2. Open **Settings → Tins**, choose the Share button for your personal tin, and enter the second account's email. In a separate browser profile or private window, sign in or create an account with that email.
3. Look for a dot on the Settings gear. Open **Settings → Invitations** and accept. Browse the first account's shared recipes, then open one and try **Save a copy** or **Print recipe**. Editing the copy leaves the original intact.
4. In the first account, create a Family Tin under Settings and open it from the tin selector. Choose **Invite family**, enter the second account’s email, and share the link or have them accept in Settings. As the second account, confirm you can add a recipe and invite another member. The founder can read the contribution, and its author can edit it.
5. Offer ownership in Settings and accept it from the second account. The first account can now leave. Previously contributed files stay with the family tin.

## Local testing scope

Run the automated invitation, recipe permissions, copy, and ownership checks from the project folder:

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

The tests create disposable SQLite databases with synthetic accounts and recipes. They leave your `instance` folder and live Firebase project untouched.

Invitations appear in the recipient's Settings on the same Family Tin instance. A copyable invitation link is also available after sending. Real use across devices needs a hosted HTTPS instance and an email verification and password reset flow. The PWA includes a manifest, home-screen icons, and a service worker. Settings includes desktop and mobile installation instructions. The app requires a live connection for recipes, and phone installation needs an HTTPS deployment. Adding from a photo attaches the original files for manual transcription.

## Rehearse the Firestore data transfer

Run these commands from the project folder with Node.js, npm, and Java installed:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-firestore.txt
$env:npm_config_cache = Join-Path $PWD '.venv/npm-cache'
$env:FIREBASE_EMULATORS_PATH = Join-Path $PWD '.venv/firebase-emulators'
npx.cmd --yes firebase-tools@15.37.0 emulators:exec --only firestore --project demo-family-tin --config firebase.emulator.json ".venv\Scripts\python.exe -B -m unittest discover -s tests -v"
```

The rehearsal runs the sharing flows against disposable SQLite fixtures, copies their resulting records to the local `demo-family-tin` emulator, and reads them back for comparison, including photo bytes. Flask still uses SQLite for normal requests. The emulator settings and rules are local test configuration.

Use `--only auth,firestore,storage` in the command above to also exercise the new storage adapter. That check writes recipe, membership, invitation, and account records to Firestore, uploads a photo to the private Storage emulator bucket, and reads everything back through a fresh connection. The adapter is tested in isolation and is not selected by the Flask app yet.

The Flask photo path can use a private bucket by setting `FAMILY_TIN_PHOTO_BUCKET` with a separate `FAMILY_TIN_DATA` directory. It stores new photo bytes in the bucket and checks recipe permissions before serving them. Existing SQLite photo bytes remain readable. The demo integration test also verifies that removing a photo from an original recipe leaves a saved copy intact.

Setting `FAMILY_TIN_FIRESTORE_PREFERENCES=1` with Firebase Authentication stores theme preferences by Firebase UID. The emulator test verifies that a theme survives a fresh app and a fresh SQLite database while a different account still gets the default theme.

## Try Firebase Authentication locally

Use the same emulator command above with `--only auth,firestore` to run both integration checks. For a manual browser test, start the Auth emulator in one terminal:

```powershell
$env:npm_config_cache = Join-Path $PWD '.venv/npm-cache'
npx.cmd --yes firebase-tools@15.37.0 emulators:start --only auth --project demo-family-tin --config firebase.emulator.json
```

Start Flask in a second terminal with a separate demo data folder:

```powershell
$env:FAMILY_TIN_AUTH = 'firebase-emulator'
$env:FIREBASE_AUTH_EMULATOR_HOST = '127.0.0.1:9099'
$env:FAMILY_TIN_DATA = Join-Path $PWD '.venv/auth-demo-data'
.\.venv\Scripts\python.exe app.py
```

Create a demo account, open the verification link printed by the emulator, and sign in with the account email and password. Firebase Auth manages those credentials, and Family Tin stores the linked nickname and recipe data in the demo SQLite database. Use a fresh PowerShell terminal for the normal local app.

## Cloud Run staging

The Dockerfile runs Flask through Gunicorn and serves a health check at `/api/health`. Cloud Run requires `FAMILY_TIN_AUTH=firebase` and `FAMILY_TIN_FIREBASE_API_KEY` from the `family-tin` Firebase web app configuration. Add the deployed service hostname under Firebase Authentication’s **Authorized domains** before testing Google sign-in.

Use a separately named staging service with a maximum of one instance. The container uses disposable SQLite data for profiles, tins, and recipes. Those records can disappear when the instance is replaced. Firebase test accounts persist until removed from Firebase Authentication. Use synthetic data until the Firestore backend is connected.

The Cloud Run upload and Docker build use file allowlists that exclude the local `instance` folder, virtual environment, and test logs.

For phone sign-in, enable the **Phone** provider in Firebase Authentication and allow the countries you plan to test in the SMS region policy. Sign in to Family Tin with a verified email or Google account first, then choose **Settings → Link a phone number**. After linking, **Sign in with phone** opens the same Family Tin profile.
