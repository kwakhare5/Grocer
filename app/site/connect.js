const button = document.querySelector('#connect');
const status = document.querySelector('#status');

if (button && status) {
  button.addEventListener('click', async () => {
    button.disabled = true;
    button.textContent = 'Opening Swiggy…';
    status.textContent = 'Opening Swiggy sign-in…';
    try {
      const target = button.dataset.connectUrl;
      if (target) {
        window.location.assign(target);
        return;
      }
      const response = await fetch('/connect', { method: 'POST' });
      if (!response.ok) {
        status.textContent = 'Swiggy sign-in is unavailable right now. Please try again.';
        button.textContent = 'Try again';
        return;
      }
      window.location.assign('/connect/start');
    } catch {
      status.textContent = 'Could not reach Grocer. Please check your connection and try again.';
      button.textContent = 'Try again';
    } finally {
      button.disabled = false;
    }
  });
}
