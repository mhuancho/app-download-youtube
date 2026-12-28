# Download YouTube — web

Interfaz web de Download YouTube (HTML/CSS/JS + **Vite** para build).
Las descargas las hace el servidor local `descargar_web.py` en tu PC
(yt-dlp + ffmpeg + mutagen), que además sirve esta misma carpeta para uso local.

## Requisitos

- Node 18+ (para `npm` / build / dev)
- Python 3.10+ con `yt-dlp`, `imageio-ffmpeg`, `mutagen` (para el servidor local)

## Desarrollo local

```bash
cd app-download-youtube
npm install
npm run dev        # http://localhost:5173 + servidor Python en :8765 (se levanta solo)
```

`npm run dev` (y también `npm run preview`) levantan **Vite + el servidor local
Python** (`descargar_web.py`, :8765) juntos: si el :8765 ya está corriendo, usan
ese; al cerrar Vite se cierra el Python que lanzó. El plugin elige el Python que
tenga `yt-dlp` / `imageio-ffmpeg` / `mutagen` instalados.

Si prefieres arrancar el servidor por separado (o para usar la web desplegada
en Netlify):

```bash
python descargar_web.py   # http://127.0.0.1:8765
```

## Build

```bash
cd app-download-youtube
npm run build      # genera app-download-youtube/dist/ (index.html + assets con hash)
                   # y empaqueta el servidor local: dist/servidor-local/
                   # + dist/servidor-local.zip (descargar_web.py,
                   # descargar_youtube.py, INICIAR.bat/.sh, LEEME.txt, requirements.txt)
npm run preview    # sirve app-download-youtube/dist/ en http://localhost:4173
```

El ZIP (`dist/servidor-local.zip`, también servido por `descargar_web.py` en
`/servidor-local.zip`) es el que ofrece el botón **«Descargar servidor local (.zip)»**
de la web: se descomprime en la biblioteca y se ejecuta `INICIAR.bat`
(o `python descargar_web.py`).

## Desplegar en Netlify (https://app.netlify.com/)

**A) Conectando el repo (Netlify genera el build):**
el `netlify.toml` de la raíz ya trae
`base = "app-download-youtube"`, `command = "npm run build"`, `publish = "dist"`; Netlify hace
`npm install` + `npm run build` y publica `app-download-youtube/dist`.

**B) Con Netlify CLI (desde tu PC):**

```bash
cd app-download-youtube
npm install
npx netlify-cli deploy --build --prod      # usa netlify.toml (build + publish)
# o: npm run build && npx netlify-cli deploy --prod --dir=dist
```

**C) Deploy manual (arrastrar):**
`npm run build` y arrastra la carpeta **`app-download-youtube/dist/`** en
app.netlify.com → **Add new site → Deploy manually**.
(También se puede arrastrar `app-download-youtube/` directo: la fuente es estática y funciona sin build.)

> Si el repo conectado a Netlify contiene **solo esta carpeta** (sin la biblioteca),
> el build encuentra los `.py` en `servidor-local/` y arma igual `servidor-local.zip`.
> Si tampoco están ahí, el build termina bien pero avisa que falta el ZIP.

## Modo nube (que funcione online, sin tu PC)

Para que la web desplegada en Netlify descargue **sin depender de tu PC**, el
backend Python se aloja en un hosting público (Render) en *modo nube*:

```bash
cd app-download-youtube
npm run cloud          # arma cloud/backend-nube/ (+ .zip) para subir a GitHub
```

Luego sigue **`cloud/README.md`**: subir `cloud/backend-nube/` a un repo de
GitHub → Render (Blueprint con `render.yaml`) → copiar la URL y `API_TOKEN` →
en la web: Ajustes → API = `https://…onrender.com`, Token = `API_TOKEN`.
En modo nube la API expone `GET /api/jobs/<id>/archivo` y la web muestra el
botón **Guardar archivo…** (eliges dónde guardarlo en tu dispositivo). Para fijar la URL
por defecto en el build: variable `VITE_API_URL` (Netlify → Environment
variables) — o simplemente el campo de Ajustes.

## Uso

1. En tu PC: `python descargar_web.py` → abre <http://127.0.0.1:8765>.
2. Si abres la web desde Netlify: engranaje (**Ajustes**) → la API debe decir
   `http://127.0.0.1:8765`. El servidor ya responde con CORS abierto y
   `Access-Control-Allow-Private-Network: true`. Si Chrome pregunta si permitir
   el acceso a la red local, acepta.
3. Pega una URL de YouTube o escribe el nombre de la canción, elige **MP3** o
   **MP4** → **Descargar**.
4. Cuando la descarga quede **Listo**, pulsa **Guardar archivo…**: el navegador
   te pide **dónde guardarlo** (diálogo *Guardar como* en Chrome/Edge; en otros
   navegadores va a tu carpeta de Descargas).

### Si YouTube responde 403 Forbidden

`descargar_youtube.descargar()` reintenta solo: rota el cliente de YouTube
(`web_safari`, `tv`, `tv_simply`, `ios`, `android_vr`, `mweb`, ...) y espera
entre intentos (2, 4, 8, 12, 15, 20 s). En la cola se ve «Reintento N/6».

Si persiste: en **Ajustes → Cookies de YouTube** elige tu navegador (Chrome,
Edge, Firefox…), o por línea de comando:

```bash
python descargar_youtube.py "URL" mp3 --cookies chrome
python descargar_youtube.py "URL" mp3 --reintentos 8
```

## API del servidor local (`descargar_web.py`)

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/health` | estado, versión de yt-dlp, `nube` y `auth` |
| GET | `/api/jobs` | descargas de la sesión (estado, intento, log) |
| GET | `/api/jobs/<id>` | una descarga |
| GET | `/api/jobs/<id>/archivo` | el MP3/MP4 descargado (para el «Guardar como») |
| POST | `/api/descargar` | `{ "url": "...", "modo": "mp3\|mp4", "cookies": "" }` o `{ "urls": [...] }` |

La app es solo para descargar: no hay cajones ni biblioteca. El archivo queda
en `_DESCARGAS` del servidor (local) y el navegador lo guarda donde elijas.

## Archivos

```
app-download-youtube/
  index.html       estructura de la página
  styles.css       estilos (tema oscuro, responsive)
  app.js           lógica (cola, ajustes, historial) — sin dependencias
  favicon.svg
  package.json     scripts: dev / build / preview (Vite)
  vite.config.js   salida: dist/ + empaquetado del servidor local (plugin)
  servidor-local/  plantillas del ZIP: LEEME.txt, INICIAR.bat, INICIAR.sh, requirements.txt
                   + copias de descargar_web.py y descargar_youtube.py que sincroniza
                   cada build (así un repo que solo tenga esta carpeta arma el ZIP)
  dist/            resultado de npm run build (generado, ignorado por git):
                   index.html + assets/ + servidor-local/ + servidor-local.zip
  README.md
```

## Notas

- La web es solo la interfaz: no sube tu música ni necesita backend en Netlify.
- El servidor local escucha solo en `127.0.0.1` (tu PC).
- Uso personal: descarga solo contenido que tengas derecho a usar.
