/* Sticky frosted header state */
const header = document.querySelector('.site-header');
if (header) {
  const onScroll = () => {
    header.classList.toggle('is-scrolled', window.scrollY > 12);
  };
  onScroll();
  window.addEventListener('scroll', onScroll, { passive: true });
}

/* Lightweight scroll reveals (respects reduced motion) */
const reveals = Array.from(document.querySelectorAll('.reveal'));
const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
if (reveals.length) {
  if (reduceMotion || !('IntersectionObserver' in window)) {
    for (const el of reveals) el.classList.add('is-visible');
  } else {
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            entry.target.classList.add('is-visible');
            observer.unobserve(entry.target);
          }
        }
      },
      { threshold: 0.14, rootMargin: '0px 0px -40px 0px' },
    );
    for (const el of reveals) observer.observe(el);
  }
}

/* Animated iPhone Telegram chat demo */
const chat = document.querySelector('#demo-chat');
const viewport = document.querySelector('.chat-viewport');

if (chat && viewport) {
  const steps = Array.from(chat.querySelectorAll('[data-demo-step]'));
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  function createTypingBubble() {
    const bubble = document.createElement('div');
    bubble.className = 'msg msg-in msg-typing';
    bubble.setAttribute('aria-hidden', 'true');
    bubble.innerHTML = '<span></span><span></span><span></span>';
    return bubble;
  }

  function scrollToBottom() {
    requestAnimationFrame(() => {
      viewport.scrollTo({ top: viewport.scrollHeight, behavior: 'smooth' });
    });
  }

  function resetChat() {
    for (const step of steps) {
      step.classList.remove('is-visible', 'has-tapback');
      const tapTarget = step.querySelector('[data-demo-tap]');
      if (tapTarget) tapTarget.classList.remove('is-tapped');
    }
    const existingTyping = chat.querySelector('.msg-typing');
    if (existingTyping) existingTyping.remove();
    viewport.scrollTop = 0;
  }

  async function runLoop() {
    viewport.classList.add('is-animated');
    chat.classList.add('is-animated');

    while (true) {
      if (document.hidden) {
        await sleep(500);
        continue;
      }

      resetChat();
      await sleep(450);

      for (const step of steps) {
        if (document.hidden) break;

        if (step.classList.contains('msg-in') || step.classList.contains('msg-block')) {
          const typing = createTypingBubble();
          chat.insertBefore(typing, step);
          scrollToBottom();
          await sleep(700);
          typing.remove();
        }

        step.classList.add('is-visible');
        scrollToBottom();

        const tapTarget = step.querySelector('[data-demo-tap]');
        if (tapTarget) {
          await sleep(900);
          tapTarget.classList.add('is-tapped');
          await sleep(360);
          tapTarget.classList.remove('is-tapped');
          await sleep(220);
        } else {
          await sleep(step.classList.contains('msg-out') ? 560 : 1150);
        }
      }

      await sleep(2300);
    }
  }

  runLoop();
}

/* Interactive Safety Gate demo */
const gateStates = {
  text: {
    blocked: true,
    badge: 'Blocked',
    amount: 'No money spent',
    text: 'Order not placed. Text replies can never spend money. Tap the confirmation button in Telegram instead.',
  },
  tap: {
    blocked: false,
    badge: 'Approved',
    amount: '₹63 bill matched',
    text: 'Exact cart, address, and ₹63 total verified against Swiggy. Order proceeds only after this physical tap.',
  },
};

const gateTabs = Array.from(document.querySelectorAll('.gate-tab'));
const gateResult = document.querySelector('#gate-result');
const gateBadge = document.querySelector('#gate-badge');
const gateAmount = document.querySelector('#gate-amount');
const gateText = document.querySelector('#gate-text');

if (gateTabs.length && gateResult && gateBadge && gateText) {
  for (const tab of gateTabs) {
    tab.addEventListener('click', () => {
      const state = gateStates[tab.dataset.gate];
      if (!state) return;
      for (const item of gateTabs) {
        const active = item === tab;
        item.classList.toggle('is-active', active);
        item.setAttribute('aria-selected', String(active));
      }
      gateBadge.textContent = state.badge;
      if (gateAmount) gateAmount.textContent = state.amount;
      gateText.textContent = state.text;
      gateResult.classList.toggle('is-blocked', state.blocked);
      gateResult.classList.toggle('is-approved', !state.blocked);
    });
  }
}

/* Also wire secondary connect button in closing banner */
const closingConnect = document.querySelector('#connect-closing');
const primaryConnect = document.querySelector('#connect');
if (closingConnect && primaryConnect) {
  closingConnect.addEventListener('click', () => {
    primaryConnect.click();
  });
}
