const params = new URLSearchParams(window.location.search);
if (params.has("code") || params.has("state")) {
  window.history.replaceState(null, "", window.location.pathname + window.location.hash);
}
