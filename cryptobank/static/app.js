// Reload pages restored from the back/forward cache so signed-out users never see stale protected content.
window.addEventListener('pageshow', function (event) {
  if (event.persisted) {
    window.location.reload();
  }
});

// Theme switch: Obsidian (dark) and Ivory (light). The choice is remembered in this browser only.
(function () {
  var button = document.getElementById('themeToggle');
  if (!button) { return; }
  var root = document.documentElement;
  function sync() {
    var ivory = root.getAttribute('data-theme') === 'ivory';
    button.setAttribute('aria-pressed', ivory ? 'true' : 'false');
    button.querySelector('.theme-name').textContent = ivory ? 'Ivory' : 'Obsidian';
  }
  button.addEventListener('click', function () {
    var next = root.getAttribute('data-theme') === 'ivory' ? 'obsidian' : 'ivory';
    root.setAttribute('data-theme', next);
    root.setAttribute('data-bs-theme', next === 'ivory' ? 'light' : 'dark');
    try { localStorage.setItem('cb-theme', next); } catch (e) {}
    sync();
  });
  sync();
})();
