function $(selector) {
  return document.querySelector(selector);
}

function $$(selector) {
  return Array.from(document.querySelectorAll(selector));
}

const csrfToken = $('meta[name="csrf-token"]').content;

function showToast(text, type) {
  const toast = document.createElement('div');
  toast.className = 'toast toast-' + (type || 'success');
  toast.textContent = text;
  $('#toasts').append(toast);
  setTimeout(function () { toast.remove(); }, 6000);
}

async function api(url, body) {
  const options = { headers: { 'X-CSRF-Token': csrfToken } };
  if (body !== undefined) {
    options.method = 'POST';
    if (body instanceof FormData) {
      options.body = body;
    } else {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }
  }
  let response;
  try {
    response = await fetch(url, options);
  } catch (error) {
    throw new Error('Could not reach the server. Check your internet connection.');
  }
  const data = await response.json().catch(function () {
    return { error: response.status === 413 ? 'Photo must be 5 MB or smaller.' : 'Something went wrong.' };
  });
  if (!response.ok) throw new Error(data.error || 'Something went wrong.');
  return data;
}

async function loadCaptcha() {
  const form = $('#accept-form');
  const siteKey = document.body.dataset.turnstile;
  if (siteKey) {
    if (window.turnstile) {
      if (form.dataset.widget) window.turnstile.reset(form.dataset.widget);
      else form.dataset.widget = window.turnstile.render('#turnstile-box', { sitekey: siteKey });
    } else if (!$('#turnstile-script')) {
      const script = document.createElement('script');
      script.id = 'turnstile-script';
      script.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
      script.onload = loadCaptcha;
      script.onerror = function () { script.remove(); showToast('CAPTCHA could not load.', 'error'); };
      document.head.append(script);
    }
    return;
  }
  form.elements.captcha_answer.value = '';
  try {
    const captcha = await api('/api/captcha');
    form.elements.captcha_id.value = captcha.id;
    $('#captcha-img').src = captcha.image;
  } catch (error) {
    showToast(error.message, 'error');
  }
}

function openAcceptForm() {
  $('#accept-open').hidden = true;
  $('#accept-form').hidden = false;
  loadCaptcha();
}

document.addEventListener('submit', async function (event) {
  const form = event.target;
  if (!form.hasAttribute('data-api')) return;
  event.preventDefault();
  if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) return;

  const button = form.querySelector('button:not([type="button"])');
  const errorBox = form.querySelector('[data-form-error]');
  button.disabled = true;
  button.classList.add('loading');
  if (errorBox) errorBox.hidden = true;
  try {
    const data = await api(form.getAttribute('action'), new FormData(form));
    if (data.redirect && data.redirect !== window.location.pathname) {
      window.location.assign(data.redirect);
    } else {
      window.history.replaceState(null, '', window.location.pathname + window.location.search);
      window.location.reload();
    }
  } catch (error) {
    if (errorBox) {
      errorBox.textContent = error.message;
      errorBox.hidden = false;
    } else {
      showToast(error.message, 'error');
    }
    button.disabled = false;
    button.classList.remove('loading');
    if (form.id === 'accept-form') loadCaptcha();
  }
});

const themeButton = $('#theme-toggle');
function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  themeButton.setAttribute('aria-checked', theme === 'dark');
}
setTheme(document.documentElement.dataset.theme);
themeButton.addEventListener('click', function () {
  const theme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  setTheme(theme);
  try { localStorage.setItem('foodloop-theme', theme); } catch (error) { console.warn('Theme not saved'); }
});

$('#menu-btn').addEventListener('click', function () {
  const open = $('#nav').classList.toggle('open');
  this.setAttribute('aria-expanded', open);
});

const clockDifference = new Date(document.body.dataset.now) - Date.now();

function updateCountdowns() {
  $$('[data-deadline]').forEach(function (element) {
    const left = new Date(element.dataset.deadline) - (Date.now() + clockDifference);
    if (left <= 0) {
      element.textContent = 'EXPIRED';
      element.classList.add('expired');
      const area = element.closest('.food-card, main');
      area.querySelectorAll('[data-hide-expired]').forEach(function (item) { item.hidden = true; });
      return;
    }
    const seconds = Math.floor(left / 1000);
    const days = Math.floor(seconds / 86400);
    const parts = [Math.floor(seconds / 3600) % 24, Math.floor(seconds / 60) % 60, seconds % 60];
    const clock = parts.map(function (n) { return String(n).padStart(2, '0'); }).join(':');
    element.textContent = (days ? days + 'd ' : '') + clock + ' left';
  });
}
updateCountdowns();
setInterval(updateCountdowns, 1000);

$$('img[data-fallback]').forEach(function (image) {
  function useFallback() {
    if (image.src.indexOf(image.dataset.fallback) === -1) image.src = image.dataset.fallback;
  }
  image.addEventListener('error', useFallback);
  if (image.complete && image.naturalWidth === 0) useFallback();
});

if ($('#accept-open')) {
  $('#accept-open').addEventListener('click', openAcceptForm);
  if ($('#captcha-new')) $('#captcha-new').addEventListener('click', loadCaptcha);
  if (window.location.hash === '#accept') openAcceptForm();
}

if ($('#photo')) {
  $('#photo').addEventListener('change', function () {
    const file = this.files[0];
    $('#photo-preview').hidden = !file;
    if (file) $('#photo-preview').src = URL.createObjectURL(file);
  });
}

if ($('#role')) {
  const toggleNgoFields = function () {
    $$('[data-ngo-only]').forEach(function (element) { element.hidden = $('#role').value !== 'ngo'; });
  };
  $('#role').addEventListener('change', toggleNgoFields);
  toggleNgoFields();
}

if ($('#enable-alerts') && 'Notification' in window && Notification.permission === 'default') {
  $('#enable-alerts').hidden = false;
  $('#enable-alerts').addEventListener('click', async function () {
    await Notification.requestPermission();
    this.hidden = true;
  });
}

if (document.body.dataset.role) {
  let lastCount = Number($('#unread').textContent);
  setInterval(async function () {
    try {
      const data = await api('/api/notifications/unread');
      $('#unread').textContent = data.count;
      $('#unread').hidden = data.count === 0;
      if (data.count > lastCount) {
        showToast(data.latest);
        if ('Notification' in window && Notification.permission === 'granted') {
          new Notification('FoodLoop', { body: data.latest });
        }
      }
      lastCount = data.count;
    } catch (error) {
      console.warn('Could not check notifications');
    }
  }, 30000);
}

// bar under each countdown: how much of the pickup window is left
$$('.meter').forEach(function (meter) {
  const start = new Date(meter.dataset.from).getTime();
  const end = new Date(meter.dataset.to).getTime();
  const left = (end - (Date.now() + clockDifference)) / (end - start);
  meter.firstElementChild.style.width = Math.max(0, Math.min(1, left)) * 100 + '%';
});

// on phones each table row becomes a card, so every cell needs its column name
$$('table').forEach(function (table) {
  const names = Array.from(table.querySelectorAll('thead th')).map(function (th) { return th.textContent.trim(); });
  table.querySelectorAll('tbody tr').forEach(function (row) {
    Array.from(row.children).forEach(function (cell, i) {
      if (cell.colSpan === 1) cell.dataset.label = names[i] || '';
    });
  });
});

setTimeout(function () {
  $$('.toast').forEach(function (toast) { toast.remove(); });
}, 8000);
