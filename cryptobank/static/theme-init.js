// Runs before first paint so the saved theme never flashes. Kept external because the CSP blocks inline scripts.
(function () {
  var theme = 'obsidian';
  try { theme = localStorage.getItem('cb-theme') || theme; } catch (e) {}
  var root = document.documentElement;
  root.setAttribute('data-theme', theme);
  root.setAttribute('data-bs-theme', theme === 'ivory' ? 'light' : 'dark');
})();
