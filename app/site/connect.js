const buttons = document.querySelectorAll('#connect, #connect-closing');
const status = document.querySelector('#status');

for (const button of buttons) {
  button.addEventListener('click', async () => {
    button.disabled = true;
    button.textContent = 'Opening Swiggy…';
    if (status) {
      status.textContent = 'Opening Swiggy sign-in…';
    }
    try {
      const target = button.dataset.connectUrl;
      if (target) {
        window.location.assign(target);
        return;
      }
      const response = await fetch('/connect', { method: 'POST' });
      if (!response.ok) {
        if (status) {
          status.textContent = 'Swiggy sign-in is unavailable right now. Please try again.';
        }
        button.textContent = 'Try again';
        return;
      }
      window.location.assign('/connect/start');
    } catch {
      if (status) {
        status.textContent = 'Could not reach Grocer. Please check your connection and try again.';
      }
      button.textContent = 'Try again';
    } finally {
      button.disabled = false;
    }
  });
}
