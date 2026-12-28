/* Download YouTube — front-end (sin dependencias) */
(function () {
  'use strict';

  var $ = function (id) { return document.getElementById(id); };

  var ENV_API = (typeof import.meta !== 'undefined' && import.meta.env && import.meta.env.VITE_API_URL) || '';
  var DEFAULT_API = ENV_API || 'http://127.0.0.1:8765';
  var LS_API = 'osd_api';
  var LS_COOKIES = 'osd_cookies';
  var LS_TOKEN = 'osd_token';
  var LS_HIST = 'osd_hist';

  var apiBase = '';
  var conectado = false;
  var modoNube = false;
  var jobsCache = [];
  var vistos = {};
  var primeraCarga = true;
  var ocultos = {};
  var bajando = {};
  var ultimaFirma = '';
  var timer = null;

  var ICO_BAJAR = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" ' +
    'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M12 3v12"/><path d="m7 11 5 5 5-5"/><path d="M4 20h16"/></svg>';

  /* ------------------------------ utilidades ------------------------------ */

  function computeApiBase() {
    var esLocal = (location.hostname === '127.0.0.1' || location.hostname === 'localhost') &&
                  location.port === '8765';
    var stored = localStorage.getItem(LS_API);
    if (stored !== null) {
      var v = stored.trim().replace(/\/+$/, '');
      // '' guardado = "mismo origen :8765"; fuera de ahí se usa la API por defecto
      return (v === '' && !esLocal) ? DEFAULT_API : v;
    }
    return esLocal ? '' : DEFAULT_API;
  }

  function apiUrl(path) { return apiBase + path; }

  function tokenActual() { return localStorage.getItem(LS_TOKEN) || ''; }

  function pedir(path, opts) {
    opts = opts || {};
    var ctrl = new AbortController();
    var ms = opts.timeout || 8000;
    var t = setTimeout(function () { ctrl.abort(); }, ms);
    var init = { method: opts.method || 'GET', signal: ctrl.signal };
    var headers = opts.headers || {};
    var tok = tokenActual();
    if (tok) headers['X-API-Token'] = tok;
    init.headers = headers;
    if (opts.body) init.body = opts.body;
    return fetch(apiUrl(path), init).then(function (r) {
      if (!r.ok) {
        return r.json().catch(function () { return {}; }).then(function (j) {
          throw new Error(j.error || ('HTTP ' + r.status));
        });
      }
      return r.json();
    }).finally(function () { clearTimeout(t); });
  }

  function toast(texto, tipo) {
    var box = $('toasts');
    var t = document.createElement('div');
    t.className = 'toast' + (tipo ? ' ' + tipo : '');
    t.textContent = texto;
    box.appendChild(t);
    setTimeout(function () { t.remove(); }, 4200);
  }

  /* ------------------------------ conexión -------------------------------- */

  function pintarConexion() {
    var pill = $('conn');
    pill.classList.toggle('pill-on', conectado);
    pill.classList.toggle('pill-off', !conectado);
    $('conn-txt').innerHTML = !conectado ? 'Sin conexión'
      : '<span class="solo-ancho">Servidor conectado</span><span class="solo-estrecho">Conectado</span>';
    $('offline-banner').hidden = conectado;
  }

  function comprobarConexion() {
    return pedir('/api/health', { timeout: 3000 }).then(function (h) {
      conectado = !!(h && h.ok);
      if (conectado) {
        modoNube = !!h.nube;
      }
      pintarModo();
      pintarConexion();
      return conectado;
    }).catch(function () {
      conectado = false;
      pintarConexion();
      return false;
    });
  }

  function pintarModo() {
    ['p-hint-local', 'p-zip-local', 'p-pie-local'].forEach(function (id) {
      var e = $(id);
      if (e) e.hidden = modoNube;
    });
    var e2 = $('p-nube');
    if (e2) e2.hidden = !modoNube;
  }

  /* -------------------------------- cola ---------------------------------- */

  function hayActivos() {
    return jobsCache.some(function (j) {
      return j.estado === 'en_cola' || j.estado === 'descargando' || j.estado === 'reintentando';
    });
  }

  function programarPoll(ms) {
    clearTimeout(timer);
    timer = setTimeout(actualizarJobs, ms == null ? 1200 : ms);
  }

  function actualizarJobs() {
    if (document.hidden) { programarPoll(4000); return; }
    pedir('/api/jobs', { timeout: 4000 }).then(function (r) {
      conectado = true;
      pintarConexion();
      jobsCache = r.jobs || [];
      procesarTransiciones();
      pintarJobs();
      programarPoll(hayActivos() ? 1000 : 3000);
    }).catch(function () {
      conectado = false;
      pintarConexion();
      programarPoll(5000);
    });
  }

  function procesarTransiciones() {
    jobsCache.forEach(function (j) {
      var prev = vistos[j.id];
      if (!primeraCarga && prev !== j.estado) {
        if (j.estado === 'listo') {
          addHistorial(j);
          toast('Listo: ' + (j.archivo || j.url), 'ok');
        } else if (j.estado === 'error') {
          toast('Error: ' + (j.error || j.url), 'err');
        }
      }
      vistos[j.id] = j.estado;
    });
    primeraCarga = false;
  }

  function textoEstado(j) {
    if (j.estado === 'en_cola') return 'En cola';
    if (j.estado === 'descargando') return 'Descargando';
    if (j.estado === 'reintentando') return 'Reintento ' + (j.intento || 1) + '/' + (j.intentos || '?');
    if (j.estado === 'listo') return 'Listo';
    if (j.estado === 'error') return 'Error';
    return j.estado || '';
  }

  function iconoEstado(j) {
    if (j.estado === 'listo') return '✓';
    if (j.estado === 'error') return '✕';
    if (j.estado === 'en_cola') return '…';
    return '';
  }

  function crearBoton(texto, clase, ayuda, alPulsar) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'btn ' + clase;
    b.textContent = texto;
    b.title = ayuda;
    b.addEventListener('click', alPulsar);
    return b;
  }

  function pintarJobs() {
    var cont = $('jobs');
    var tpl = $('tpl-job');
    var lista = jobsCache.filter(function (j) { return !ocultos[j.id]; });
    lista.sort(function (a, b) { return (b.creado || 0) - (a.creado || 0); });

    // El sondeo casi siempre trae lo mismo: sin cambios no se repinta, así no se
    // pierde un clic en los botones.
    var firma = JSON.stringify([lista, bajando]);
    if (firma === ultimaFirma) return;
    ultimaFirma = firma;

    // al repintar, los "Registro" que estaban abiertos siguen abiertos
    var abiertos = {};
    cont.querySelectorAll('.job-log[open]').forEach(function (d) {
      abiertos[d.closest('.job').dataset.id] = true;
    });

    cont.textContent = '';
    $('jobs-empty').hidden = lista.length > 0;

    lista.forEach(function (j) {
      var node = tpl.content.firstElementChild.cloneNode(true);
      var listo = j.estado === 'listo';
      var titulo = listo && j.archivo ? j.archivo.replace(/\.(mp3|mp4)$/i, '') : (j.url || '');
      node.classList.add('job--' + j.estado);
      node.querySelector('.job-ico').textContent = iconoEstado(j);
      node.querySelector('.job-title').textContent = titulo;
      node.querySelector('.job-title').title = titulo;
      node.querySelector('.job-badge').textContent = textoEstado(j);

      var partes = [String(j.modo || '').toUpperCase()];
      if (j.estado === 'reintentando') partes.push('intento ' + j.intento + '/' + j.intentos);
      // sin "https://" ni el ?si= de compartir, para que quepa en una línea
      if (listo && j.archivo) {
        partes.push(String(j.url || '').replace(/^https?:\/\/(www\.)?/, '')
          .replace(/([?&])si=[^&]*&?/, '$1').replace(/[?&]$/, ''));
      }
      if (j.estado === 'error' && j.error) partes.push(j.error);
      if (j.estado === 'descargando' && j.mensaje) partes.push(j.mensaje);
      node.querySelector('.job-sub').textContent = partes.join(' · ');

      if (listo) {
        var acciones = node.querySelector('.job-actions');
        var ocupado = !!bajando[j.id];
        var bajar = crearBoton(
          ocupado ? 'Bajando…' : 'Descargar ' + String(j.modo || '').toUpperCase(),
          'btn-primary job-dl', 'Lo guarda en tu carpeta de Descargas',
          function () { descargarArchivo(j); });
        bajar.insertAdjacentHTML('afterbegin', ICO_BAJAR);
        bajar.disabled = ocupado;
        acciones.appendChild(bajar);
        if (typeof window.showSaveFilePicker === 'function') {
          acciones.appendChild(crearBoton('Guardar en…', 'btn-ghost', 'Elige dónde guardar el archivo',
            function () { guardarArchivo(j); }));
        }
      }

      var log = j.log || [];
      var det = node.querySelector('.job-log');
      node.dataset.id = j.id;
      det.open = !!abiertos[j.id];
      if (log.length) {
        var pre = det.querySelector('pre');
        pre.textContent = log.slice(-40).map(function (l) {
          return '+' + l.t + 's  ' + l.m;
        }).join('\n');
      } else {
        det.remove();
      }
      cont.appendChild(node);
    });
  }

  function _bajarBlob(blob, nombre) {
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = nombre;
    document.body.appendChild(a);
    a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 5000);
  }

  function _traerArchivo(j) {
    var headers = {};
    var tok = tokenActual();
    if (tok) headers['X-API-Token'] = tok;
    return fetch(apiUrl('/api/jobs/' + j.id + '/archivo'), { headers: headers }).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.blob();
    });
  }

  // Descarga directa: el archivo va a la carpeta de Descargas del navegador.
  function descargarArchivo(j) {
    var nombre = j.archivo || ('descarga.' + (j.modo || 'mp3'));
    bajando[j.id] = true;
    pintarJobs();
    _traerArchivo(j).then(function (blob) {
      _bajarBlob(blob, nombre);
      toast('Descargado: ' + nombre, 'ok');
    }).catch(function () {
      toast('No se pudo bajar el archivo', 'err');
    }).finally(function () {
      delete bajando[j.id];
      pintarJobs();
    });
  }

  // Pide al usuario DONDE guardar (dialogo Guardar como de Chrome/Edge). El boton
  // solo se muestra si el navegador trae showSaveFilePicker.
  function guardarArchivo(j) {
    var nombre = j.archivo || ('descarga.' + (j.modo || 'mp3'));
    window.showSaveFilePicker({ suggestedName: nombre }).then(function (handle) {
      return _traerArchivo(j).then(function (blob) {
        return handle.createWritable().then(function (w) {
          return w.write(blob).then(function () { return w.close(); });
        });
      }).then(function () { toast('Guardado: ' + nombre, 'ok'); });
    }).catch(function (e) {
      if (e && e.name === 'AbortError') return;   // cancelo el dialogo
      toast('No se pudo guardar el archivo', 'err');
    });
  }

  /* ------------------------------ historial ------------------------------- */

  function leerHist() {
    try { return JSON.parse(localStorage.getItem(LS_HIST) || '[]') || []; }
    catch (e) { return []; }
  }

  function addHistorial(j) {
    var h = leerHist();
    if (h.some(function (x) { return x.id === j.id; })) return;
    h.unshift({ id: j.id, archivo: j.archivo || j.url, modo: j.modo, ts: Date.now() });
    localStorage.setItem(LS_HIST, JSON.stringify(h.slice(0, 30)));
    pintarHistorial();
  }

  function pintarHistorial() {
    var h = leerHist();
    var ul = $('history');
    ul.textContent = '';
    $('history-empty').hidden = h.length > 0;
    h.forEach(function (x) {
      var li = document.createElement('li');
      var nombre = document.createElement('span');
      nombre.className = 'h-name';
      nombre.textContent = x.archivo || '';
      var meta = document.createElement('span');
      meta.className = 'h-meta';
      var hora = '';
      try { hora = new Date(x.ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }); } catch (e) {}
      meta.textContent = [(x.modo || '').toUpperCase(), hora].filter(Boolean).join(' · ');
      li.appendChild(nombre);
      li.appendChild(meta);
      ul.appendChild(li);
    });
  }

  /* ------------------------------ acciones -------------------------------- */

  function cookiesActuales() { return localStorage.getItem(LS_COOKIES) || ''; }

  function setBotonDescargando(busy) {
    var b = $('btn-descargar');
    b.disabled = busy;
  }

  function encolar(payload) {
    return pedir('/api/descargar', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      timeout: 8000
    });
  }

  function sinConexion(mensaje) {
    conectado = false;
    pintarConexion();
    toast(mensaje || 'No se pudo conectar al servidor local (python descargar_web.py)', 'err');
  }

  function initEventos() {
    $('form-descarga').addEventListener('submit', function (ev) {
      ev.preventDefault();
      var url = $('in-url').value.trim();
      if (!url) { toast('Escribe una URL o el nombre de la canción', 'err'); $('in-url').focus(); return; }
      var modo = document.querySelector('input[name="modo"]:checked').value;
      setBotonDescargando(true);
      encolar({ url: url, modo: modo, cookies: cookiesActuales() }).then(function (r) {
        $('in-url').value = '';
        var n = (r.jobs || []).length;
        toast(n > 1 ? 'Encoladas ' + n + ' descargas' : 'En cola…', 'ok');
        programarPoll(250);
      }).catch(function () {
        sinConexion();
      }).finally(function () {
        setBotonDescargando(false);
      });
    });

    $('btn-paste').addEventListener('click', function () {
      if (!navigator.clipboard || !navigator.clipboard.readText) {
        toast('Pega con Ctrl+V en el campo', 'err');
        return;
      }
      navigator.clipboard.readText().then(function (t) {
        if (t) { $('in-url').value = t.trim(); $('in-url').focus(); }
      }).catch(function () {
        toast('El navegador no dio permiso al portapapeles: pega con Ctrl+V', 'err');
      });
    });

    $('btn-lote').addEventListener('click', function () {
      var lineas = $('txt-lista').value.split(/\r?\n/)
        .map(function (s) { return s.trim(); })
        .filter(function (s) { return s && s.charAt(0) !== '#'; });
      if (!lineas.length) { toast('Pega al menos una canción o URL', 'err'); return; }
      var modo = $('chk-mp4-lote').checked ? 'mp4' : 'mp3';
      var btn = $('btn-lote');
      btn.disabled = true;
      encolar({ urls: lineas, modo: modo, cookies: cookiesActuales() }).then(function (r) {
        $('txt-lista').value = '';
        toast('Encoladas ' + ((r.jobs || []).length) + ' descargas', 'ok');
        programarPoll(250);
      }).catch(function () {
        sinConexion();
      }).finally(function () { btn.disabled = false; });
    });

    $('btn-limpiar').addEventListener('click', function () {
      jobsCache.forEach(function (j) {
        if (j.estado === 'listo' || j.estado === 'error') ocultos[j.id] = true;
      });
      pintarJobs();
    });

    $('btn-historial').addEventListener('click', function () {
      localStorage.removeItem(LS_HIST);
      pintarHistorial();
    });
  }

  /* ------------------------------- ajustes -------------------------------- */

  function abrirAjustes() {
    $('in-api').value = apiBase || '';
    $('sel-cookies').value = localStorage.getItem(LS_COOKIES) || '';
    $('in-token').value = tokenActual();
    $('dlg-settings').showModal();
  }

  function guardarAjustes() {
    var v = $('in-api').value.trim().replace(/\/+$/, '');
    localStorage.setItem(LS_API, v);
    localStorage.setItem(LS_COOKIES, $('sel-cookies').value);
    localStorage.setItem(LS_TOKEN, $('in-token').value.trim());
    apiBase = computeApiBase();
    comprobarConexion().then(function (ok) {
      toast(ok ? 'Ajustes guardados · conectado' : 'Ajustes guardados · sin conexión', ok ? 'ok' : 'err');
      programarPoll(500);
    });
  }

  function initAjustes() {
    $('btn-settings').addEventListener('click', abrirAjustes);
    $('banner-settings').addEventListener('click', abrirAjustes);
    $('dlg-settings').addEventListener('close', function () {
      if ($('dlg-settings').returnValue === 'save') guardarAjustes();
    });
    $('btn-test').addEventListener('click', function () {
      var v = $('in-api').value.trim().replace(/\/+$/, '');
      var ctrl = new AbortController();
      var t = setTimeout(function () { ctrl.abort(); }, 3000);
      var hdr = {};
      var tk = $('in-token').value.trim();
      if (tk) hdr['X-API-Token'] = tk;
      fetch(v + '/api/health', { signal: ctrl.signal, headers: hdr }).then(function (r) {
        clearTimeout(t);
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      }).then(function (h) {
        toast('Conexión OK · ' + (h.app || 'servidor') + ' v' + (h.version || '') +
              ' · yt-dlp ' + (h.yt_dlp || '?'), 'ok');
      }).catch(function () {
        clearTimeout(t);
        toast('No responde ' + (v || 'el servidor local'), 'err');
      });
    });
  }

  /* -------------------------------- arranque ------------------------------ */

  function init() {
    apiBase = computeApiBase();
    pintarHistorial();
    initEventos();
    initAjustes();
    comprobarConexion().then(function () { programarPoll(400); });
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) programarPoll(200);
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
