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
// Plantillas versionadas: LEEME.txt, INICIAR.bat, INICIAR.sh, requirements.txt
const PLANTILLAS = path.join(__dirname, 'servidor-local');

/**
 * Al hacer `npm run build`:
 *   - copia descargar_web.py + descargar_youtube.py + plantillas a dist/servidor-local/
 *   - genera dist/servidor-local.zip (para el boton "Descargar servidor local" de la web)
 */
function empaquetarServidorLocal() {
  return {
    name: 'empaquetar-servidor-local',
    apply: 'build',
    closeBundle() {
      const dist = path.resolve(__dirname, 'dist');
      const outDir = path.join(dist, 'servidor-local');
      fs.rmSync(outDir, { recursive: true, force: true });
      fs.mkdirSync(outDir, { recursive: true });

      const archivos = {};
      for (const nombre of PYTHON) {
        archivos[nombre] = fs.readFileSync(path.join(REPO, nombre));
      }
      if (fs.existsSync(PLANTILLAS)) {
        for (const nombre of fs.readdirSync(PLANTILLAS)) {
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
    const script = path.join(REPO, 'descargar_web.py');
    proc = spawn(py.cmd, [...py.pre, script, '--no-browser'], {
      cwd: REPO,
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
