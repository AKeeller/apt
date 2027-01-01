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
let timer;
for (const block of document.querySelectorAll('.command')) {
  const button = document.createElement('button');
  button.innerHTML = '<svg aria-hidden="true"><use href="#aa-copy"/></svg> Copy';
  button.setAttribute('aria-label', 'Copy ' + block.dataset.label);
  block.append(button);
  button.addEventListener('click', async () => {
    const code = block.querySelector('code');
    try {
      await navigator.clipboard.writeText(code.textContent);
      feedback.textContent = 'Copied to clipboard';
    } catch {
      const selection = window.getSelection();
      selection.selectAllChildren(code);
      feedback.textContent = 'Text selected. Copy it manually.';
    }
    clearTimeout(timer);
    timer = setTimeout(() => { feedback.textContent = ''; }, 2300);
  });
}
