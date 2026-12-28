'use strict';
(() => {
  let installPrompt = null;
  let installing = false;
  const standalone = window.matchMedia('(display-mode: standalone)');
  const installed = () => standalone.matches || navigator.standalone === true;
  const buttons = () => document.querySelectorAll('[data-install-app]');
  function updateInstallButtons() {
    document.documentElement.classList.toggle('pwa-installed', installed());
    buttons().forEach(button => { button.hidden = installed(); button.disabled = installing; });
  }
  window.addEventListener('beforeinstallprompt', event => {
    event.preventDefault();
    installPrompt = event;
    updateInstallButtons();
  });
  window.addEventListener('appinstalled', () => {
    installPrompt = null;
    installing = false;
    updateInstallButtons();
  });
  standalone.addEventListener?.('change', updateInstallButtons);
  function installHelp() {
    const dialog = document.getElementById('install-help');
    if (dialog && typeof dialog.showModal === 'function') {
      if (!dialog.open) dialog.showModal();
    } else {
      alert('Chrome/Edge: menu → Install app or Add to Home screen. iPhone/iPad Safari: Share → Add to Home Screen. In Telegram, open this site in your device browser first.');
    }
  }
  document.addEventListener('click', async event => {
    if (!event.target.closest('[data-install-app]') || installing || installed()) return;
    if (!installPrompt) { installHelp(); return; }
    const prompt = installPrompt;
    installPrompt = null;
    installing = true;
    updateInstallButtons();
    try {
      await prompt.prompt();
      await prompt.userChoice;
    } catch (_) {
      installHelp();
    } finally {
      installing = false;
      updateInstallButtons();
    }
  });
  updateInstallButtons();
  if (window.isSecureContext && 'serviceWorker' in navigator) {
    // No private session state is passed to the service worker.
    navigator.serviceWorker.register('/sw.js', {scope:'/'}).catch(() => {});
  }
})();
