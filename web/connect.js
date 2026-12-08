const form = document.querySelector("#connect-form");
const phone = document.querySelector("#phone");
const error = document.querySelector("#form-error");
const button = form.querySelector("button");

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  error.textContent = "";
  phone.removeAttribute("aria-invalid");
  const number = phone.value.trim();
  if (!/^[6-9]\d{9}$/.test(number)) {
    error.textContent = "Enter a valid 10-digit Indian mobile number.";
    phone.setAttribute("aria-invalid", "true");
    phone.focus();
    return;
  }

  button.disabled = true;
  button.textContent = "Opening WhatsApp…";
  try {
    const response = await fetch("/api/connect/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ phone_number: `+91${number}` }),
    });
    if (!response.ok) throw new Error("Connect request failed");
    const data = await response.json();
    if (typeof data.whatsapp_url !== "string") throw new Error("Invalid WhatsApp link");
    const url = new URL(data.whatsapp_url);
    if (url.protocol !== "https:" || !["wa.me", "api.whatsapp.com"].includes(url.hostname) || url.username || url.password || url.port) {
      throw new Error("Invalid WhatsApp link");
    }
    window.location.assign(url.href);
  } catch {
    error.textContent = "We couldn’t start your connection. Please try again.";
  } finally {
    button.disabled = false;
    button.textContent = "Continue to WhatsApp ↗";
  }
});
