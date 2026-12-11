function bindConnectForm(form) {
  const phone = form.querySelector('input[name="phone"]');
  const error = form.querySelector(".form-error");
  const button = form.querySelector('button[type="submit"]');
  if (!phone || !error || !button) return;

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
      if (
        url.protocol !== "https:" ||
        !["wa.me", "api.whatsapp.com"].includes(url.hostname) ||
        url.username ||
        url.password ||
        url.port
      ) {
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
}

document.querySelectorAll(".connect-form").forEach(bindConnectForm);

/* Modals (Connect + Quick Jump) */
const connectModal = document.querySelector("#connect-modal");
const paletteModal = document.querySelector("#palette-modal");
const paletteInput = document.querySelector("#palette-input");
const mobileDrawer = document.querySelector("#mobile-drawer");
const mobileMenuBtn = document.querySelector("#mobile-menu-btn");

function setModal(modal, open, focusTarget) {
  if (!modal) return;
  modal.hidden = !open;
  if (open && focusTarget) focusTarget.focus();
}

document.querySelectorAll("[data-open-connect]").forEach((trigger) => {
  trigger.addEventListener("click", (event) => {
    if (!connectModal) return;
    event.preventDefault();
    if (mobileDrawer) mobileDrawer.hidden = true;
    if (mobileMenuBtn) mobileMenuBtn.setAttribute("aria-expanded", "false");
    setModal(paletteModal, false);
    setModal(connectModal, true, document.querySelector("#phone"));
  });
});

document.querySelectorAll("[data-close-modal]").forEach((btn) => {
  btn.addEventListener("click", () => setModal(connectModal, false));
});

document.querySelectorAll("[data-open-palette]").forEach((btn) => {
  btn.addEventListener("click", () => setModal(paletteModal, true, paletteInput));
});

document.querySelectorAll("[data-close-palette]").forEach((btn) => {
  btn.addEventListener("click", () => setModal(paletteModal, false));
});

[connectModal, paletteModal].forEach((modal) => {
  if (!modal) return;
  modal.addEventListener("click", (event) => {
    if (event.target === modal) setModal(modal, false);
  });
});

document.addEventListener("keydown", (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    const isClosed = paletteModal ? paletteModal.hidden : true;
    setModal(paletteModal, isClosed, paletteInput);
  } else if (event.key === "Escape") {
    setModal(connectModal, false);
    setModal(paletteModal, false);
  }
});

if (paletteInput) {
  const items = Array.from(document.querySelectorAll("#palette-list li"));
  paletteInput.addEventListener("input", () => {
    const q = paletteInput.value.trim().toLowerCase();
    items.forEach((li) => {
      li.hidden = q ? !li.textContent.toLowerCase().includes(q) : false;
    });
  });
}

document.querySelectorAll("[data-palette-item]").forEach((link) => {
  link.addEventListener("click", () => setModal(paletteModal, false));
});

if (mobileMenuBtn && mobileDrawer) {
  mobileMenuBtn.addEventListener("click", () => {
    const nextOpen = mobileDrawer.hidden;
    mobileDrawer.hidden = !nextOpen;
    mobileMenuBtn.setAttribute("aria-expanded", String(nextOpen));
  });
  mobileDrawer.querySelectorAll("a").forEach((link) => {
    link.addEventListener("click", () => {
      mobileDrawer.hidden = true;
      mobileMenuBtn.setAttribute("aria-expanded", "false");
    });
  });
}

/* Interactive Bento & Architecture Tabs */
document.querySelectorAll("[data-tab-group]").forEach((tab) => {
  tab.addEventListener("click", () => {
    const group = tab.dataset.tabGroup;
    const target = tab.dataset.tab;
    document.querySelectorAll(`[data-tab-group="${group}"]`).forEach((btn) => {
      const active = btn === tab;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", String(active));
    });
    const stage = document.querySelector(`[data-panel-group="${group}"]`);
    if (!stage) return;
    stage.querySelectorAll("[data-panel]").forEach((panel) => {
      const active = panel.dataset.panel === target;
      panel.hidden = !active;
      panel.classList.toggle("is-active", active);
    });
  });
});

/* Tool Chip Filter */
const toolFilter = document.querySelector("#tool-filter");
const toolChips = Array.from(document.querySelectorAll("#tool-chip-grid span"));
if (toolFilter && toolChips.length) {
  toolFilter.addEventListener("input", () => {
    const q = toolFilter.value.trim().toLowerCase();
    toolChips.forEach((chip) => {
      const match = q && chip.textContent.toLowerCase().includes(q);
      chip.classList.toggle("is-match", Boolean(match));
      chip.classList.toggle("is-dim", Boolean(q && !match));
    });
  });
}
