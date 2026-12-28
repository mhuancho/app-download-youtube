// Arma cloud/backend-nube/ con todo lo necesario para subir a GitHub y
// desplegar en Render (o cualquier hosting Python).
//   Uso:  npm run cloud   (desde app-download-youtube)
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { zipSync } from 'fflate';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const WEB = path.resolve(__dirname, '..');
const REPO = path.resolve(WEB, '..');
const OUT = path.join(__dirname, 'backend-nube');

fs.rmSync(OUT, { recursive: true, force: true });
fs.mkdirSync(OUT, { recursive: true });

// Los .py salen de la biblioteca (carpeta padre) o, si el repo es solo la web,
// de las copias en servidor-local/ (las mantiene `npm run build`).
function leerPy(nombre) {
  for (const dir of [REPO, WEB, path.join(WEB, 'servidor-local')]) {
    const ruta = path.join(dir, nombre);
    if (fs.existsSync(ruta)) return fs.readFileSync(ruta);
  }
  throw new Error(`No encontre ${nombre} (ni en ${REPO} ni en servidor-local/)`);
}

const files = {};
for (const nombre of ['descargar_web.py', 'descargar_youtube.py']) {
  files[nombre] = leerPy(nombre);
}
files['requirements.txt'] = fs.readFileSync(path.join(WEB, 'servidor-local', 'requirements.txt'));
for (const nombre of ['render.yaml', 'Procfile', 'README.md']) {
  files[nombre] = fs.readFileSync(path.join(__dirname, nombre));
}
files['.gitignore'] = Buffer.from('__pycache__/\n*.pyc\n_DESCARGAS/\n.env\n');

for (const [nombre, data] of Object.entries(files)) {
  fs.writeFileSync(path.join(OUT, nombre), data);
}
const zipped = {};
for (const [nombre, data] of Object.entries(files)) {
  zipped[`backend-nube/${nombre}`] = new Uint8Array(data);
}
fs.writeFileSync(path.join(__dirname, 'backend-nube.zip'), zipSync(zipped, { level: 9 }));
console.log(`cloud/backend-nube/ y cloud/backend-nube.zip listos (${Object.keys(files).length} archivos)`);

// Carpeta de despliegue en la biblioteca (la que se sube al repo de GitHub que
// lee Render): si existe ../api-download-youtube, se refresca con los mismos
// archivos (los 7 en la raiz; no toca nada mas que haya ahi, p. ej. .git).
const DEPLOY = path.resolve(REPO, 'api-download-youtube');
if (fs.existsSync(DEPLOY)) {
  for (const [nombre, data] of Object.entries(files)) {
    fs.writeFileSync(path.join(DEPLOY, nombre), data);
  }
  console.log(`api-download-youtube/ actualizado (${Object.keys(files).length} archivos)`);
}
