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
    viewport.scrollTo({ top: viewport.scrollHeight, behavior: 'smooth' });
  }

  function resetChat() {
    for (const step of steps) {
      step.classList.remove('is-visible');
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

        if (step.classList.contains('msg-in')) {
          const typing = createTypingBubble();
          chat.insertBefore(typing, step);
          scrollToBottom();
          await sleep(800);
          typing.remove();
        }

        step.classList.add('is-visible');
        scrollToBottom();

        const tapTarget = step.querySelector('[data-demo-tap]');
        if (tapTarget) {
          await sleep(900);
          tapTarget.classList.add('is-tapped');
          await sleep(500);
        } else {
          await sleep(step.classList.contains('msg-out') ? 600 : 1200);
        }
      }

      await sleep(2200);
    }
  }

  runLoop();
}

const gateStates = {
  text: {
    blocked: true,
    badge: 'Blocked',
    text: 'Order not placed. Text replies can never spend money — tap the button in Telegram instead.',
  },
  tap: {
    blocked: false,
    badge: 'Approved',
    text: 'Verified ₹63 bill matched. Order proceeds only after this physical tap.',
  },
};

const gateTabs = Array.from(document.querySelectorAll('.gate-tab'));
const gateResult = document.querySelector('#gate-result');
const gateBadge = document.querySelector('#gate-badge');
const gateText = document.querySelector('#gate-text');

if (gateTabs.length && gateResult && gateBadge && gateText) {
  for (const tab of gateTabs) {
    tab.addEventListener('click', () => {
      const state = gateStates[tab.dataset.gate];
      if (!state) return;
      for (const item of gateTabs) item.classList.remove('is-active');
      tab.classList.add('is-active');
      gateBadge.textContent = state.badge;
      gateText.textContent = state.text;
      gateResult.classList.toggle('is-blocked', state.blocked);
      gateResult.classList.toggle('is-approved', !state.blocked);
    });
  }
}
