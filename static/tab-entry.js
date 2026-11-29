// Apply the arrival transition before the incoming tab can be painted.
try {
  const key = 'family-tin-tab-transition';
  const destination = sessionStorage.getItem(key);
  sessionStorage.removeItem(key);
  if (destination === location.href) {
    document.documentElement.classList.add('recipe-tab-entering');
  }
} catch {
  // Tab links still work when browser storage is unavailable.
}
