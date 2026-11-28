# The Family Tin

A local test build of the installable family recipe web app. It uses Flask and SQLite.

## Run in VS Code on Windows

Extract the contents of this ZIP to `D:\RevTek Studios\Labs\Family Tin`, then open that folder in VS Code. Use Python 3.10 or later. In the integrated PowerShell terminal:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open http://127.0.0.1:5000 and choose **Create an account**. These commands use the virtual environment directly, so activating a PowerShell script is unnecessary. Data lives under the project's `instance` folder and survives server restarts.

## Try it with two accounts

1. Create an account and add a recipe. New recipes are shareable with people who already have access to the tin. To make a recipe visible just to you, check **Shush**.
2. Open **Settings → Share My Tin**, enter the second account's email, and send the invitation. In a separate browser profile or private window, sign in or create an account with that email.
3. Look for a dot on the Settings gear. Open **Settings → Invitations** and accept. Browse the first account's shared recipes, then open one and try **Save a copy** or **Print recipe**. Editing the copy leaves the original intact.
4. In the first account, create a Family Tin under Settings. Invite the second account. Add a recipe there as the second account. Confirm that the founder can read it but cannot edit it.
5. Offer ownership in Settings and accept it from the second account. The first account can now leave. Previously contributed files stay with the family tin.

## Local testing scope

Run the automated invitation, recipe permissions, copy, and ownership checks from the project folder:

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

The tests create disposable SQLite databases with synthetic accounts and recipes. They leave your `instance` folder and live Firebase project untouched.

Invitations appear in the recipient's Settings on the same Family Tin instance. A copyable invitation link is also available after sending. Real use across devices needs a hosted HTTPS instance and an email verification and password reset flow. The PWA includes a manifest, home-screen icons, and a service worker. Settings includes desktop and mobile installation instructions. The app requires a live connection for recipes, and phone installation needs an HTTPS deployment. Adding from a photo attaches the original files for manual transcription.
