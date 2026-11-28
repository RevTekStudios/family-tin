import { initializeApp } from "https://www.gstatic.com/firebasejs/13.4.0/firebase-app.js";
import {
  getAuth, GoogleAuthProvider, inMemoryPersistence, setPersistence, signInWithPopup,
} from "https://www.gstatic.com/firebasejs/13.4.0/firebase-auth.js";

const form = document.querySelector("[data-google-config]");
const button = form.querySelector("button");
const status = form.querySelector("[role=status]");
const auth = getAuth(initializeApp(JSON.parse(form.dataset.googleConfig)));

try {
  await setPersistence(auth, inMemoryPersistence);
  button.disabled = false;
} catch {
  status.textContent = "Google sign-in is unavailable. Reload to try again.";
  status.hidden = false;
}

button.addEventListener("click", async () => {
  button.disabled = true;
  status.hidden = true;
  try {
    const { user } = await signInWithPopup(auth, new GoogleAuthProvider());
    form.elements.id_token.value = await user.getIdToken();
    form.requestSubmit();
  } catch {
    status.textContent = "Google sign-in did not finish. Try again.";
    status.hidden = false;
    button.disabled = false;
  }
});
