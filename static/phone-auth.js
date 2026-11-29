const panel = document.querySelector('[data-phone-auth]');
const reauth = panel.querySelector('[data-phone-reauth]');
const send = panel.querySelector('[data-phone-send]');
const verify = panel.querySelector('[data-phone-verify]');
const status = panel.querySelector('[data-phone-status]');
const phone = send.querySelector('input');
const code = verify.querySelector('input[autocomplete="one-time-code"]');
const messages = {
  'auth/invalid-phone-number': 'Enter a phone number with its country code.',
  'auth/invalid-verification-code': 'That code didn’t match. Check the text and try again.',
  'auth/code-expired': 'This code expired. Request a new one.',
  'auth/credential-already-in-use': 'That number is linked to a different Firebase account.',
  'auth/provider-already-linked': 'Your account already has a linked phone number.',
  'auth/operation-not-allowed': 'Phone sign-in is not enabled for this number or region.',
  'auth/too-many-requests': 'Too many attempts. Wait before requesting another code.',
};

async function busy(button, action) {
  button.disabled = true;
  status.textContent = '';
  try {
    await action();
  } catch (error) {
    status.textContent = messages[error.code] || 'Could not finish. Check your details and try again.';
  } finally {
    button.disabled = false;
  }
}

async function initialize() {
  const [{ initializeApp }, authApi] = await Promise.all([
    import('https://www.gstatic.com/firebasejs/13.4.0/firebase-app.js'),
    import('https://www.gstatic.com/firebasejs/13.4.0/firebase-auth.js'),
  ]);
  const app = initializeApp(JSON.parse(panel.dataset.config), 'family-tin-phone');
  const auth = authApi.initializeAuth(app, {
    persistence: authApi.inMemoryPersistence,
    popupRedirectResolver: authApi.browserPopupRedirectResolver,
  });
  let confirmation;
  let verifier;

  if (reauth) {
    const password = reauth.querySelector('input');
    const confirm = reauth.querySelector('button');
    const google = reauth.querySelector('[data-phone-google]');
    const authorize = async operation => {
      try {
        const { user } = await operation();
        if (user.uid !== panel.dataset.uid || !user.emailVerified) {
          await authApi.signOut(auth);
          status.textContent = 'Use the verified account you signed into Family Tin with.';
          return;
        }
        if (user.phoneNumber) {
          status.textContent = 'Your account already has a linked phone number.';
          return;
        }
        reauth.hidden = true;
        send.hidden = false;
        phone.focus();
      } finally {
        password.value = '';
      }
    };
    reauth.addEventListener('submit', event => {
      event.preventDefault();
      busy(confirm, () => authorize(() => authApi.signInWithEmailAndPassword(
        auth, panel.dataset.email, password.value,
      )));
    });
    google.addEventListener('click', () => busy(google, () => authorize(
      () => authApi.signInWithPopup(auth, new authApi.GoogleAuthProvider()),
    )));
    confirm.disabled = google.disabled = false;
  }

  const sendButton = send.querySelector('button');
  send.addEventListener('submit', event => {
    event.preventDefault();
    busy(sendButton, async () => {
      const number = phone.value.replace(/[\s().-]/g, '');
      if (!/^\+[1-9]\d{6,14}$/.test(number)) {
        status.textContent = messages['auth/invalid-phone-number'];
        return;
      }
      if (reauth && auth.currentUser?.uid !== panel.dataset.uid) return;
      confirmation = null;
      verify.hidden = true;
      code.value = '';
      verifier ??= new authApi.RecaptchaVerifier(auth, send.querySelector('[data-phone-recaptcha]'), { size: 'normal' });
      try {
        confirmation = reauth
          ? await authApi.linkWithPhoneNumber(auth.currentUser, number, verifier)
          : await authApi.signInWithPhoneNumber(auth, number, verifier);
        verify.hidden = false;
        status.textContent = 'Code sent.';
        code.focus();
      } finally {
        verifier.clear();
        verifier = null;
      }
    });
  });
  sendButton.disabled = false;

  const verifyButton = verify.querySelector('button');
  verify.addEventListener('submit', event => {
    event.preventDefault();
    busy(verifyButton, async () => {
      if (!confirmation) return;
      const result = await confirmation.confirm(code.value.trim());
      const { user } = result;
      if (reauth) {
        verify.hidden = send.hidden = true;
        status.textContent = 'Phone number linked.';
        return;
      }
      if (authApi.getAdditionalUserInfo(result)?.isNewUser && !user.email) {
        // Firebase creates a phone-only identity on first use. Discard this
        // attempt's empty identity so the number remains available to link.
        await authApi.deleteUser(user);
        verify.hidden = true;
        status.textContent = 'Sign in with email or Google first, then link your phone in Settings.';
        return;
      }
      verify.elements.id_token.value = await user.getIdToken();
      HTMLFormElement.prototype.submit.call(verify);
    });
  });
}

initialize().catch(() => { status.textContent = 'Phone sign-in is unavailable. Reload to try again.'; });
