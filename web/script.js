const root = document.documentElement;
const theme = document.getElementById('theme');
const system = window.matchMedia('(prefers-color-scheme: dark)');
let preference;
try {
  preference = localStorage.getItem('theme');
} catch {
  // The system theme still works when storage is disabled.
}

function applyTheme() {
  const dark = preference ? preference === 'dark' : system.matches;
  root.dataset.theme = dark ? 'dark' : 'light';
  theme.querySelector('use').setAttribute('href', dark ? '#aa-sun' : '#aa-moon');
  theme.setAttribute('aria-label', dark ? 'Use light theme' : 'Use dark theme');
}

theme.hidden = false;
theme.addEventListener('click', () => {
  preference = root.dataset.theme === 'dark' ? 'light' : 'dark';
  applyTheme();
  try {
    localStorage.setItem('theme', preference);
  } catch {
    // Keep the selection for this page only.
  }
});
system.addEventListener('change', applyTheme);
applyTheme();

const feedback = document.getElementById('feedback');
// Matching path commands let the front sheet morph into a check and back.
const sheet = 'M8 11 L8 18 Q8 21 11 21 L18 21 Q21 21 21 18 L21 11 Q21 8 18 8 L11 8 Q8 8 8 11';
const check = 'M4 12 L9 17 Q10 18 11 17 L20 7 Q20 7 20 7 L20 7 Q20 7 20 7 L20 7 Q20 7 20 7';
let timer;
let copiedIcon;

function showCopied(icon) {
  if (copiedIcon && copiedIcon !== icon) {
    copiedIcon.classList.remove('copied');
    copiedIcon.lastElementChild.setAttribute('d', sheet);
  }
  if (icon) {
    icon.classList.add('copied');
    icon.lastElementChild.setAttribute('d', check);
  }
  copiedIcon = icon;
}

for (const block of document.querySelectorAll('.command')) {
  const button = document.createElement('button');
  button.innerHTML = `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      stroke-width="1.7" stroke-linecap="round">
    <path d="M15 5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2"/>
    <path d="${sheet}"/>
  </svg> Copy`;
  const icon = button.querySelector('svg');
  button.setAttribute('aria-label', 'Copy ' + block.dataset.label);
  block.append(button);
  button.addEventListener('click', async () => {
    const code = block.querySelector('code');
    try {
      await navigator.clipboard.writeText(code.textContent);
      showCopied(icon);
      feedback.textContent = 'Copied to clipboard';
    } catch {
      showCopied(null);
      const selection = window.getSelection();
      selection.selectAllChildren(code);
      feedback.textContent = 'Text selected. Copy it manually.';
    }
    clearTimeout(timer);
    timer = setTimeout(() => {
      showCopied(null);
      feedback.textContent = '';
    }, 2300);
  });
}

// Keep published setup and key links useful even when their sections are closed.
function openSection(hash) {
  const section = document.getElementById(hash.slice(1));
  if (section?.matches('main > details')) section.open = true;
}

openSection(location.hash);
window.addEventListener('hashchange', () => openSection(location.hash));
for (const link of document.querySelectorAll('a[href^="#"]')) {
  link.addEventListener('click', () => openSection(link.hash));
}
