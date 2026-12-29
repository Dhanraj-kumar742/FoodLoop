const LEAFLET_URL = 'https://unpkg.com/leaflet@1.9.4/dist/leaflet';
const INDIA = [20.5937, 78.9629];
const CONTROLS = ['scrollWheelZoom', 'dragging', 'touchZoom', 'doubleClickZoom', 'boxZoom', 'keyboard'];

function loadScript(url) {
  return new Promise(function (resolve, reject) {
    const script = document.createElement('script');
    script.src = url;
    const timer = setTimeout(failed, 12000);
    function failed() {
      clearTimeout(timer);
      script.remove();
      reject(new Error('Could not load the map.'));
    }
    script.onload = function () { clearTimeout(timer); resolve(); };
    script.onerror = failed;
    document.head.append(script);
  });
}

function popup(point) {
  const box = document.createElement('div');
  box.className = 'map-popup';
  const link = document.createElement('a');
  link.href = point.link;
  link.textContent = point.title;
  const text = document.createElement('p');
  text.textContent = point.text;
  box.append(link, text);
  return box;
}

async function createLeafletMap(canvas, points, onPick) {
  if (!window.L) {
    const style = document.createElement('link');
    style.rel = 'stylesheet';
    style.href = LEAFLET_URL + '.css';
    document.head.append(style);
    await loadScript(LEAFLET_URL + '.js');
  }
  const map = L.map(canvas, {
    scrollWheelZoom: false, dragging: false, touchZoom: false,
    doubleClickZoom: false, boxZoom: false, keyboard: false
  }).setView(INDIA, 5);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    attribution: '&copy; OpenStreetMap contributors'
  }).addTo(map);

  points.forEach(function (point) {
    L.marker([point.lat, point.lng]).addTo(map).bindPopup(popup(point));
  });
  if (points.length) {
    map.fitBounds(points.map(function (p) { return [p.lat, p.lng]; }), { padding: [30, 30], maxZoom: 14 });
  }

  let picked = null;
  if (onPick) {
    map.on('click', function (event) {
      if (picked) picked.setLatLng(event.latlng);
      else picked = L.marker(event.latlng).addTo(map);
      onPick(event.latlng.lat, event.latlng.lng);
    });
  }
  return {
    setActive: function (on) { CONTROLS.forEach(function (name) { map[name][on ? 'enable' : 'disable'](); }); },
    resize: function () { map.invalidateSize(); }
  };
}

async function createGoogleMap(canvas, points, onPick, key) {
  if (!window.google) await loadScript('https://maps.googleapis.com/maps/api/js?key=' + encodeURIComponent(key));
  const map = new google.maps.Map(canvas, { center: { lat: INDIA[0], lng: INDIA[1] }, zoom: 5, gestureHandling: 'none' });
  const bounds = new google.maps.LatLngBounds();
  points.forEach(function (point) {
    const marker = new google.maps.Marker({ position: { lat: point.lat, lng: point.lng }, map: map, title: point.title });
    const info = new google.maps.InfoWindow({ content: popup(point) });
    marker.addListener('click', function () { info.open({ anchor: marker, map: map }); });
    bounds.extend(marker.getPosition());
  });
  if (points.length) map.fitBounds(bounds);
  let picked = null;
  if (onPick) {
    map.addListener('click', function (event) {
      if (picked) picked.setPosition(event.latLng);
      else picked = new google.maps.Marker({ position: event.latLng, map: map });
      onPick(event.latLng.lat(), event.latLng.lng());
    });
  }
  return {
    setActive: function (on) { map.setOptions({ gestureHandling: on ? 'greedy' : 'none' }); },
    resize: function () {}
  };
}

function setUpMap(block) {
  const find = function (selector) { return block.querySelector(selector); };
  const openButton = find('[data-map-open]');
  const section = find('[data-map-section]');
  const shell = find('.map-shell');
  const activateButton = find('[data-map-activate]');
  const doneButton = find('[data-map-done]');
  const status = find('[data-map-status]');
  const retryButton = find('[data-map-retry]');
  const form = block.closest('form');
  const label = openButton.innerHTML;
  let map = null;
  let loading = false;

  function setStatus(text, retry) {
    status.textContent = text;
    status.hidden = !text;
    retryButton.hidden = !retry;
  }

  function setActive(on) {
    if (!map) return;
    map.setActive(on);
    shell.classList.toggle('active', on);
    activateButton.hidden = on;
    doneButton.hidden = !on;
  }

  function pick(lat, lng) {
    form.elements.lat.value = lat.toFixed(6);
    form.elements.lng.value = lng.toFixed(6);
    setStatus('Pickup point selected.');
  }

  async function start() {
    if (map) { map.resize(); return; }
    if (loading) return;
    loading = true;
    setStatus('Loading map…');
    const canvas = find('.map-canvas');
    const points = JSON.parse(block.dataset.points);
    if (form && form.elements.lat.value && !points.length) {
      points.push({ lat: Number(form.elements.lat.value), lng: Number(form.elements.lng.value), title: 'Selected point', text: '', link: '#' });
    }
    const onPick = form ? pick : null;
    const key = document.body.dataset.mapsKey;
    try {
      if (key) {
        try {
          map = await createGoogleMap(canvas, points, onPick, key);
        } catch (error) {
          canvas.replaceChildren();
        }
      }
      if (!map) map = await createLeafletMap(canvas, points, onPick);
      activateButton.hidden = false;
      if (form) setStatus('Click the map to activate it, then click your pickup point.');
      else setStatus(points.length ? '' : 'No saved location to show.');
    } catch (error) {
      setStatus('The map could not load. Check your internet connection and retry.', true);
    }
    loading = false;
  }

  openButton.addEventListener('click', function () {
    const opening = section.hidden;
    if (!opening) setActive(false);
    section.hidden = !opening;
    openButton.innerHTML = opening ? 'Hide map' : label;
    openButton.setAttribute('aria-expanded', opening);
    if (opening) start();
  });
  retryButton.addEventListener('click', start);
  activateButton.addEventListener('click', function () { setActive(true); });
  doneButton.addEventListener('click', function () { setActive(false); });
  document.addEventListener('pointerdown', function (event) { if (!shell.contains(event.target)) setActive(false); });
  document.addEventListener('keydown', function (event) { if (event.key === 'Escape') setActive(false); });
}

document.querySelectorAll('[data-map]').forEach(setUpMap);

document.querySelectorAll('[data-geo]').forEach(function (button) {
  button.addEventListener('click', function () {
    const form = button.closest('form');
    const note = form.querySelector('[data-geo-status]');
    note.textContent = 'Finding your location…';
    navigator.geolocation.getCurrentPosition(
      function (position) {
        form.elements.lat.value = position.coords.latitude.toFixed(6);
        form.elements.lng.value = position.coords.longitude.toFixed(6);
        note.textContent = 'Location saved.';
      },
      function () { note.textContent = 'Location permission was not available.'; }
    );
  });
});
