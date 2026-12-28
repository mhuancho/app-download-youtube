import { defineConfig } from 'vite';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn, spawnSync } from 'node:child_process';
import { zipSync } from 'fflate';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(__dirname, '..');
const API_LOCAL = 'http://127.0.0.1:8765/api/health';

// Archivos Python del servidor local (se empaquetan en el build)
const PYTHON = ['descargar_web.py', 'descargar_youtube.py'];
// La web en fuente, para que el servidor empaquetado sirva la interfaz en :8765
const WEB_FILES = ['index.html', 'styles.css', 'app.js', 'favicon.svg'];
// Plantillas versionadas (LEEME.txt, INICIAR.bat, INICIAR.sh, requirements.txt)
// + copias de los .py para que el repo solo-web (Netlify) sea autosuficiente.
const PLANTILLAS = path.join(__dirname, 'servidor-local');

/**
 * Busca los .py del servidor local: primero en la biblioteca (carpeta padre,
 * .../old-school/descargar_web.py), luego en esta carpeta (repo solo-web con
 * los .py en la raiz) y por ultimo en las copias de servidor-local/.
 * Devuelve { nombre: ruta } solo con los que existen.
 */
function _buscarPython() {
  const hallados = {};
  for (const nombre of PYTHON) {
    for (const dir of [REPO, __dirname, PLANTILLAS]) {
      const ruta = path.join(dir, nombre);
      if (fs.existsSync(ruta)) { hallados[nombre] = ruta; break; }
    }
  }
  return hallados;
}

/** Copia descargar_web.py y descargar_youtube.py a servidor-local/ cuando se
 *  construye desde la biblioteca: asi subir SOLO la carpeta web a GitHub
 *  (repo de Netlify) alcanza para que el build arme servidor-local.zip. */
function _sincronizarCopias() {
  for (const nombre of PYTHON) {
    const origen = path.join(REPO, nombre);
    if (!fs.existsSync(origen)) continue;   // repo solo-web: usa lo que ya hay
    const copia = path.join(PLANTILLAS, nombre);
    const datos = fs.readFileSync(origen);
    let igual = false;
    try { igual = fs.existsSync(copia) && fs.readFileSync(copia).equals(datos); } catch { /* noop */ }
    if (!igual) {
      fs.mkdirSync(PLANTILLAS, { recursive: true });
      fs.writeFileSync(copia, datos);
      console.log(`  [servidor-local] copia actualizada: servidor-local/${nombre}`);
    }
  }
}

/**
 * Al hacer `npm run build`:
 *   - copia descargar_web.py + descargar_youtube.py + plantillas a dist/servidor-local/
 *   - genera dist/servidor-local.zip (para el boton "Descargar servidor local" de la web)
 * Si los .py no estan (repo solo-web sin copias), el build sigue SIN el ZIP.
 */
function empaquetarServidorLocal() {
  return {
    name: 'empaquetar-servidor-local',
    apply: 'build',
    closeBundle() {
      const dist = path.resolve(__dirname, 'dist');
      const outDir = path.join(dist, 'servidor-local');
      fs.rmSync(outDir, { recursive: true, force: true });
      fs.rmSync(path.join(dist, 'servidor-local.zip'), { force: true });

      _sincronizarCopias();
      const py = _buscarPython();
      const faltan = PYTHON.filter((n) => !py[n]);
      if (faltan.length) {
        console.warn(`  [servidor-local] faltan ${faltan.join(', ')}: el build sigue SIN ` +
                     'servidor-local.zip (copia esos .py a la raiz del repo o a servidor-local/)');
        return;
      }
      fs.mkdirSync(outDir, { recursive: true });

      const archivos = {};
      for (const nombre of PYTHON) {
        archivos[nombre] = fs.readFileSync(py[nombre]);
      }
      if (fs.existsSync(PLANTILLAS)) {
        for (const nombre of fs.readdirSync(PLANTILLAS)) {
          if (PYTHON.includes(nombre)) continue;   // ya van arriba
          const f = path.join(PLANTILLAS, nombre);
          if (fs.statSync(f).isFile()) archivos[nombre] = fs.readFileSync(f);
        }
      }
      for (const nombre of WEB_FILES) {
        archivos[`app-download-youtube/${nombre}`] = fs.readFileSync(path.join(__dirname, nombre));
      }

      const zipped = {};
      for (const [nombre, data] of Object.entries(archivos)) {
        const destino = path.join(outDir, nombre);
        fs.mkdirSync(path.dirname(destino), { recursive: true });
        fs.writeFileSync(destino, data);
        zipped[`servidor-local/${nombre}`] = new Uint8Array(data);
      }
      const zip = zipSync(zipped, { level: 9 });
      fs.writeFileSync(path.join(dist, 'servidor-local.zip'), zip);
      console.log(`  servidor-local.zip -> ${Object.keys(archivos).length} archivos (${zip.length} bytes)`);
    },
  };
}

// --- servidor Python junto con Vite (npm run dev / npm run preview) ---------

function _pythonCmd() {
  const cands = process.platform === 'win32'
    ? [['python', []], ['py', ['-3']]]
    : [['python3', []], ['python', []]];
  // 1) primero el que tenga las dependencias (yt_dlp, imageio_ffmpeg, mutagen)
  for (const [cmd, pre] of cands) {
    try {
      const r = spawnSync(cmd, [...pre, '-c', 'import yt_dlp, imageio_ffmpeg, mutagen'],
                          { stdio: 'ignore' });
      if (r.status === 0) return { cmd, pre };
    } catch { /* sigue con el siguiente */ }
  }
  // 2) si ninguno las tiene, el primero que exista (avisara al arrancar)
  for (const [cmd, pre] of cands) {
    try {
      const r = spawnSync(cmd, [...pre, '--version'], { stdio: 'ignore' });
      if (r.status === 0) return { cmd, pre };
    } catch { /* sigue con el siguiente */ }
  }
  return null;
}

async function _servidorLocalArriba() {
  try {
    const r = await fetch(API_LOCAL, { signal: AbortSignal.timeout(700) });
    return r.ok;
  } catch {
    return false;
  }
}

/** `npm run dev` y `npm run preview` levantan tambien el servidor local Python
 *  (descargar_web.py, :8765) si no esta ya corriendo. */
function levantarServidorPython() {
  let proc = null;

  async function iniciar(server) {
    if (await _servidorLocalArriba()) {
      console.log('  [python] ya hay un servidor local en http://127.0.0.1:8765 (se usa ese)');
      return;
    }
    const py = _pythonCmd();
    if (!py) {
      console.warn('  [python] no encontre python; arranca el servidor a mano: python descargar_web.py');
      return;
    }
    const script = _buscarPython()['descargar_web.py'];
    if (!script) {
      console.warn('  [python] no encontre descargar_web.py; arranca el servidor a mano');
      return;
    }
    proc = spawn(py.cmd, [...py.pre, script, '--no-browser'], {
      cwd: path.dirname(script),
      stdio: 'inherit',
      env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
    });
    console.log(`  [python] servidor local -> http://127.0.0.1:8765 (${py.cmd} descargar_web.py)`);
    const cerrar = () => {
      try { if (proc && !proc.killed) proc.kill(); } catch { /* noop */ }
    };
    if (server && server.httpServer) server.httpServer.once('close', cerrar);
    process.once('exit', cerrar);
    process.once('SIGINT', () => { cerrar(); process.exit(0); });
    process.once('SIGTERM', () => { cerrar(); process.exit(0); });
  }

  return {
    name: 'levantar-servidor-python',
    configureServer(server) { iniciar(server); },
    configurePreviewServer(server) { iniciar(server); },
  };
}

// Download YouTube — web
//   npm run dev     -> Vite (http://localhost:5173) + servidor local Python (:8765)
//   npm run build   -> genera app-download-youtube/dist/ (+ servidor-local.zip)
//   npm run preview -> sirve app-download-youtube/dist/ en :4173 + servidor Python (:8765)
export default defineConfig({
  base: './',
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    target: 'es2019',
  },
  server: {
    port: 5173,
  },
  preview: {
    port: 4173,
  },
  plugins: [empaquetarServidorLocal(), levantarServidorPython()],
});
