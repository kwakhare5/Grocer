const button = document.querySelector('#connect');
const status = document.querySelector('#status');

button.addEventListener('click', async () => {
  button.disabled = true;
  status.textContent = 'Connecting…';
  try {
    const response = await fetch('/connect', { method: 'POST' });
    if (!response.ok) {
      status.textContent = 'Swiggy sign-in is not available yet. Please try again later.';
      return;
    }
    window.location.assign('/connect/start');
  } catch {
    status.textContent = 'Could not connect. Please try again.';
  } finally {
    button.disabled = false;
  }
});
