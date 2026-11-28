if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(console.error);
}

document.querySelectorAll('[data-submit]').forEach(select => {
  select.addEventListener('change', () => select.form.requestSubmit());
});

document.querySelector('[data-print]')?.addEventListener('click', () => window.print());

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
