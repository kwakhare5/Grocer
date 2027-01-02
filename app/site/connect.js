const buttons = document.querySelectorAll('#connect');
const status = document.querySelector('#status');

function isSafeConnectUrl(value) {
  if (typeof value !== 'string' || !value) {
    return false;
  }
  if (value.startsWith('/')) {
    return !value.startsWith('//') && !value.startsWith('/\\');
  }
  try {
    const parsed = new URL(value);
    return parsed.protocol === 'https:';
  } catch {
    return false;
  }
}

for (const button of buttons) {
  button.addEventListener('click', async () => {
    button.disabled = true;
    button.textContent = 'Opening Swiggy…';
    if (status) {
      status.textContent = 'Opening Swiggy sign-in…';
    }
    let navigating = false;
    try {
      const target = button.dataset.connectUrl;
      if (target) {
        if (!isSafeConnectUrl(target)) {
          if (status) {
            status.textContent = 'Could not open Swiggy sign-in. Invalid link.';
          }
          button.textContent = 'Try again';
          return;
        }
        navigating = true;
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
      navigating = true;
      window.location.assign('/connect/start');
    } catch {
      navigating = false;
      if (status) {
        status.textContent = 'Could not reach Grocer. Please check your connection and try again.';
      }
      button.textContent = 'Try again';
    } finally {
      if (!navigating) {
        button.disabled = false;
      }
    }
  });
}
