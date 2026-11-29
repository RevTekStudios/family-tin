const form = document.querySelector("[data-google-config]");
const button = form.querySelector("button");
const status = document.getElementById("google-sign-in-status");
const messages = {
  "auth/popup-blocked": "Allow pop-ups for Family Tin, then try Google sign-in again.",
  "auth/popup-closed-by-user": "The Google sign-in window closed. Tap the Google icon to try again.",
  "auth/unauthorized-domain": "Google sign-in is unavailable at this Family Tin address.",
  "auth/account-exists-with-different-credential": "This email already has an account. Sign in with your email and password.",
  "auth/web-storage-unsupported": "Open Family Tin in your browser and allow site storage, then try again.",
};

try {
  const [{ initializeApp }, firebase] = await Promise.all([
    import("https://www.gstatic.com/firebasejs/13.4.0/firebase-app.js"),
    import("https://www.gstatic.com/firebasejs/13.4.0/firebase-auth.js"),
  ]);
  const auth = firebase.initializeAuth(initializeApp(JSON.parse(form.dataset.googleConfig)), {
    persistence: firebase.inMemoryPersistence,
    popupRedirectResolver: firebase.browserPopupRedirectResolver,
  });

  button.addEventListener("click", async () => {
    button.disabled = true;
    status.hidden = true;
    try {
      const { user } = await firebase.signInWithPopup(auth, new firebase.GoogleAuthProvider());
      form.elements.id_token.value = await user.getIdToken();
      form.requestSubmit();
    } catch (error) {
      status.textContent = messages[error.code] || "Google sign-in did not finish. Try again.";
      status.hidden = false;
      button.disabled = false;
    }
  });
  button.disabled = false;
} catch {
  status.textContent = "Google sign-in is unavailable. Reload to try again.";
  status.hidden = false;
}
