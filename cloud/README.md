# Download YouTube — backend en la nube (modo nube)

Este backend es el mismo `descargar_web.py` pero en **modo nube**: no usa la
biblioteca local; descarga el MP3/MP4 y la web lo entrega al navegador con el
botón **Descargar** (o **Guardar en…** para elegir dónde). Así la web
desplegada en Netlify funciona **sin tu PC**.

```
web (Netlify)  ──HTTPS──►  backend Python en la nube (Render)  ──►  YouTube
   estática                  descargar_web.py --nube  (+ API_TOKEN)
```

## 1) Armar la carpeta para subir

```bash
cd app-download-youtube
npm run cloud        # crea cloud/backend-nube/ y cloud/backend-nube.zip
```

Contiene: `descargar_web.py`, `descargar_youtube.py`, `requirements.txt`,
`render.yaml`, `Procfile`, `README.md` (este), `.gitignore`.

## 2) Subir a GitHub (repo chico)

Crea un repositorio nuevo (puede ser privado) y sube **el contenido de
`cloud/backend-nube/`** a la raíz. Sin consola: GitHub → *Add file → Upload
files* → arrastra todo → *Commit changes*.

## 3) Desplegar en Render (gratis)

1. <https://dashboard.render.com/> → **New → Blueprint** → elige el repo →
   Render lee `render.yaml` y crea el servicio `download-youtube-api` con:
   - Build: `pip install -r requirements.txt`
   - Start: `python descargar_web.py --nube`
   - `API_TOKEN` generado automáticamente (guárdalo/cópialo)
   - `healthCheckPath: /api/health`
2. *(Alternativa manual: New → Web Service → repo → Runtime: Python →
   Build `pip install -r requirements.txt` → Start
   `python descargar_web.py --nube` → Environment: agrega `API_TOKEN`.)*
3. Espera el deploy y copia la URL: `https://download-youtube-api.onrender.com`
   (y el valor de `API_TOKEN` en *Environment*).

> Plan free de Render: el servicio se duerme tras ~15 min sin uso; la primera
> descarga puede tardar ~30-60 s en despertar (la web solo muestra «En cola»).

## 4) Apuntar la web (Netlify) a esa URL

En la web: **Ajustes** → *Dirección del servidor local (API)* =
`https://download-youtube-api.onrender.com`, *Token de la API* = tu
`API_TOKEN` → **Probar conexión** → **Guardar**.

Para que quede por defecto en el build: en Netlify → *Site configuration →
Environment variables* agrega `VITE_API_URL=https://download-youtube-api.onrender.com`
y haz *Trigger deploy* (el formulario de Ajustes también sirve sin rebuild).

## Si YouTube pide verificación («Sign in to confirm you're not a bot»)

Los servidores en la nube comparten IPs y YouTube suele pedir verificación
(también puede responder 403). Opciones:

- El servidor ya reintenta solo (6 intentos rotando cliente de YouTube).
- **Cookies (lo que funciona):** en tu biblioteca ejecuta
  `python _cookies_youtube.py chrome --clip` (o `edge`, `firefox`; lee las
  cookies del navegador y copia el base64 al portapapeles) y en Render →
  servicio `download-youtube-api` → *Environment* → **Add Environment
  Variable** → `YT_COOKIES_B64` = pegar (Ctrl+V) → *Save*. El servicio se
  reinicia y usa esas cookies en cada descarga.
  También sirve `YT_COOKIES` = contenido de un `cookies.txt` (formato Netscape,
  p. ej. de la extensión «Get cookies.txt LOCALLY»); o
  `python _cookies_youtube.py --archivo cookies.txt --clip` si ya lo tienes.
  Las cookies son credenciales de tu cuenta: no las compartas ni las subas a GitHub.
- Si sigue, usa el backend en tu PC (`python descargar_web.py`) en vez de la nube.

## Variables de entorno

| Variable | Uso |
|---|---|
| `API_TOKEN` | Si está, la API exige la cabecera `X-API-Token` (la web lo manda desde Ajustes). |
| `DOWNLOAD_YOUTUBE_NUBE` | `1` = modo nube (igual que `--nube`). |
| `PORT` | Lo pone el hosting (Render); el servidor escucha en `0.0.0.0:$PORT`. |
| `YT_COOKIES_B64` | Opcional: `cookies.txt` de YouTube en base64 (una línea; lo genera `_cookies_youtube.py --clip`). |
| `YT_COOKIES` | Opcional: contenido de `cookies.txt` (Netscape) para YouTube. |

## API (modo nube)

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/health` | estado (`nube: true`, `auth: true/false`) |
| POST | `/api/descargar` | `{ "url": "...", "modo": "mp3\|mp4" }` (cabecera `X-API-Token`) |
| GET | `/api/jobs` | descargas de la sesión (cabecera `X-API-Token`) |
| GET | `/api/jobs/<id>/archivo` | entrega el MP3/MP4 resultante, para «Descargar» / «Guardar en…» (cabecera `X-API-Token`) |
