if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(console.error);
}

const installButton = document.querySelector('[data-install-app]');
if (installButton) {
  const status = document.querySelector('[data-install-status]');
  let installPrompt;
  let installed = window.matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
  const showInstalled = () => {
    installed = true;
    installPrompt = null;
    installButton.hidden = true;
    status.textContent = 'Family Tin is installed.';
    status.hidden = false;
  };

  if (installed) showInstalled();
  window.addEventListener('beforeinstallprompt', event => {
    if (installed) return;
    event.preventDefault();
    installPrompt = event;
    installButton.hidden = false;
    status.hidden = true;
  });
  window.addEventListener('appinstalled', showInstalled);
  installButton.addEventListener('click', async () => {
    if (!installPrompt) return;
    const prompt = installPrompt;
    installPrompt = null;
    installButton.hidden = true;
    try {
      await prompt.prompt();
      if ((await prompt.userChoice).outcome === 'accepted' || installed) return;
      status.textContent = 'Installation canceled. You can still use your browser’s install menu.';
    } catch {
      if (installed) return;
      status.textContent = 'Use the installation steps below to add Family Tin.';
    }
    status.hidden = false;
  });
}

document.querySelectorAll('[data-submit]').forEach(select => {
  select.addEventListener('change', () => select.form.requestSubmit());
});

document.querySelector('[data-print]')?.addEventListener('click', () => window.print());

const recipeTabs = document.querySelector('[data-recipe-tabs]');
const recipeTabContent = document.querySelector('[data-recipe-tab-content]');
if (recipeTabs && recipeTabContent?.animate && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
  const transitionKey = 'family-tin-tab-transition';
  let leaving = false;
  let outgoing;
  window.addEventListener('pageshow', event => {
    if (event.persisted) {
      outgoing?.cancel();
      leaving = false;
    }
  });
  recipeTabs.addEventListener('click', async event => {
    const link = event.target.closest('a');
    if (!link || link.hasAttribute('aria-current') || event.defaultPrevented ||
        event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    if (leaving) {
      event.preventDefault();
      return;
    }
    try {
      sessionStorage.setItem(transitionKey, link.href);
    } catch {
      return;
    }
    event.preventDefault();
    leaving = true;
    outgoing = recipeTabContent.animate([{ opacity: 1 }, { opacity: .2 }], {
      duration: 85, easing: 'ease-in', fill: 'forwards',
    });
    await outgoing.finished;
    location.assign(link.href);
  });
}

document.querySelectorAll('[data-open-dialog]').forEach(button => {
  button.addEventListener('click', () => {
    const dialog = document.getElementById(button.dataset.openDialog);
    const form = dialog.querySelector('form');
    if (button.dataset.inviteAction) {
      form.action = button.dataset.inviteAction;
      dialog.querySelector('h2').textContent = button.dataset.inviteTitle;
      dialog.querySelector('[data-invite-access]').textContent = button.dataset.inviteAccess;
    }
    form?.reset();
    button.closest('dialog')?.close();
    dialog.showModal();
  });
});

document.querySelector('[data-show-dialog]')?.showModal();

document.querySelectorAll('form[data-confirm]').forEach(form => {
  form.addEventListener('submit', event => {
    if (!window.confirm(form.dataset.confirm)) event.preventDefault();
  });
});

document.querySelectorAll('[data-close-dialog]').forEach(button => {
  button.addEventListener('click', () => button.closest('dialog').close());
});

const settingsLink = document.querySelector('[data-invite-status]');
const familyInviteBadge = document.querySelector('[data-family-invite-tab] .family-invite-badge');
if (settingsLink) {
  const refreshInviteDot = async () => {
    if (document.hidden) return;

    try {
      const response = await fetch(settingsLink.dataset.inviteStatus, { redirect: 'manual' });
      if (!response.ok) return;

      const { pending, family_pending } = await response.json();
      if (familyInviteBadge) familyInviteBadge.hidden = !family_pending;
      settingsLink.querySelector('.invite-dot').hidden = !pending;
      settingsLink.setAttribute('aria-label', pending ? 'Settings, pending invitations' : 'Settings');
    } catch {
      // Keep the last known state if the connection drops.
    }
  };
  window.setInterval(refreshInviteDot, 30000);
  document.addEventListener('visibilitychange', refreshInviteDot);
}

document.querySelector('[data-copy]')?.addEventListener('click', async () => {
  const link = document.querySelector('.invite-link');
  const status = document.querySelector('#copy-status');
  try {
    await navigator.clipboard.writeText(link.value);
    status.textContent = 'Invite link copied.';
  } catch {
    link.select();
    status.textContent = 'Copy the selected link.';
  }
});

const textInvite = document.querySelector('[data-text-invite]');
if (textInvite && typeof navigator.share === 'function') {
  textInvite.addEventListener('click', async event => {
    event.preventDefault();
    try {
      await navigator.share({ text: textInvite.dataset.textInvite });
    } catch (error) {
      if (error.name !== 'AbortError') location.assign(textInvite.href);
    }
  });
}
