if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(console.error);
}

document.querySelectorAll('[data-submit]').forEach(select => {
  select.addEventListener('change', () => select.form.requestSubmit());
});

document.querySelector('[data-print]')?.addEventListener('click', () => window.print());

const recipeTabs = document.querySelector('[data-recipe-tabs]');
const recipeTabContent = document.querySelector('[data-recipe-tab-content]');
if (recipeTabs && recipeTabContent?.animate && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
  const transitionKey = 'family-tin-tab-transition';
  try {
    const destination = sessionStorage.getItem(transitionKey);
    sessionStorage.removeItem(transitionKey);
    if (destination === location.href) {
      recipeTabContent.animate([{ opacity: .2 }, { opacity: 1 }], { duration: 160, easing: 'ease-out' });
    }
  } catch {
    // Tab links still work when browser storage is unavailable.
  }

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
      dialog.querySelector('h2').textContent = `Share ${button.dataset.tinName}`;
    }
    form.reset();
    dialog.showModal();
  });
});

document.querySelectorAll('[data-close-dialog]').forEach(button => {
  button.addEventListener('click', () => button.closest('dialog').close());
});

const settingsLink = document.querySelector('[data-invite-status]');
if (settingsLink) {
  const refreshInviteDot = async () => {
    if (document.hidden) return;

    try {
      const response = await fetch(settingsLink.dataset.inviteStatus, { redirect: 'manual' });
      if (!response.ok) return;

      const { pending } = await response.json();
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
