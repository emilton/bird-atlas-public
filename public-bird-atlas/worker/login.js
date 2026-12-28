const form = document.querySelector('#login-form');
const error = document.querySelector('#login-error');
const password = document.querySelector('#password');
const reveal = document.querySelector('#reveal');
reveal.addEventListener('click', () => {
  const show = password.type === 'password';
  password.type = show ? 'text' : 'password';
  reveal.textContent = show ? 'Hide' : 'Show';
  reveal.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
  reveal.setAttribute('aria-pressed', String(show));
});
form.addEventListener('submit', async event => {
  event.preventDefault();
  if (form.getAttribute('aria-busy') === 'true') return;
  error.hidden = true;
  form.setAttribute('aria-busy', 'true');
  const button = form.querySelector('[type=submit]');
  button.disabled = true;
  document.querySelector('#submit-label').textContent = 'Signing in…';
  try {
    const response = await fetch('/auth/login', {
      method:'POST', credentials:'same-origin', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({password:password.value}),
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || 'Sign-in is temporarily unavailable. Please try again.');
    const candidate = new URLSearchParams(location.search).get('next') || '/';
    const next = candidate.startsWith('/') && !candidate.startsWith('//') && !/[\\\x00-\x1f]/.test(candidate) ? candidate : '/';
    password.value = '';
    location.replace(next + (next.includes('#') ? '' : location.hash));
  } catch (failure) {
    error.textContent = failure.message === 'Failed to fetch' ? 'Couldn’t connect. Please try again.' : failure.message;
    error.hidden = false;
    password.focus();
  } finally {
    form.removeAttribute('aria-busy');
    button.disabled = false;
    document.querySelector('#submit-label').textContent = 'Sign in';
  }
});
