# -*- coding: utf-8 -*-
"""
SERVIDOR LOCAL de Download YouTube (para la web de Netlify)

La web (carpeta app-download-youtube/) es la interfaz; las descargas las hace este servidor
con yt-dlp + ffmpeg (la app es solo para descargar: sin cajones ni biblioteca).
El archivo queda en _DESCARGAS y el navegador lo guarda donde elija el usuario
("Guardar archivo..." -> GET /api/jobs/<id>/archivo). Si YouTube responde 403
Forbidden, reintenta solo (rota el cliente de YouTube y espera entre intentos).

- Sirve la web en  http://127.0.0.1:8765  (abre el navegador solo)
- API:
    GET  /api/health      -> estado, version, yt-dlp, nube/auth
    GET  /api/jobs        -> descargas de la sesion (estado, intento, log)
    GET  /api/jobs/<id>   -> una descarga
    GET  /api/jobs/<id>/archivo -> el MP3/MP4 descargado ("Guardar como")
    POST /api/descargar   -> {"url": "...", "urls": ["..."], "modo": "mp3|mp4",
                              "cookies": "chrome"}
- CORS abierto para que funcione la web desplegada en Netlify.

Uso:
    python descargar_web.py
    python descargar_web.py --port 8765 --host 127.0.0.1 --no-browser
"""
import argparse
import io
import json
import mimetypes
import os
import queue
import shutil
import sys
import tempfile
import threading
import time
import traceback
import uuid
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, quote

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "app-download-youtube"
sys.path.insert(0, str(ROOT))
import descargar_youtube as dy  # noqa: E402

APP_NOMBRE = "Download YouTube"
APP_VERSION = "1.0"
MAX_JOBS = 60          # ultimas descargas que guarda en memoria
WORKERS = 2            # descargas simultaneas
MAX_LOTE = 40          # maximo de URLs por pedido

# Modo nube (hosting publico: Render/Railway/Fly/VPS): la web descarga directo
# al navegador, sin biblioteca ni cajones. Se activa con --nube o
# DOWNLOAD_YOUTUBE_NUBE=1. Si hay API_TOKEN, la API exige cabecera X-API-Token.
NUBE = os.environ.get("DOWNLOAD_YOUTUBE_NUBE") == "1"
API_TOKEN = os.environ.get("API_TOKEN", "").strip()
_COOKIES_NUBE = None   # cache del archivo de cookies (YT_COOKIES)

_jobs = {}             # id -> dict
_orden = []            # ids en orden de llegada
_lock = threading.Lock()
_cola = queue.Queue()


def _version_ytdlp():
    try:
        import yt_dlp
        return getattr(getattr(yt_dlp, "version", None), "__version__", "") or ""
    except Exception:  # noqa: BLE001
        return ""


def _cookies_nube():
    """En la nube no hay navegador: las cookies de YouTube salen de las env
    YT_COOKIES (contenido de un cookies.txt Netscape) o YT_COOKIES_B64 (el mismo
    archivo en base64, una sola linea). Se escriben a un archivo temporal y
    yt-dlp las usa en cada descarga (sirve para "Sign in to confirm you're not
    a bot", que YouTube pide a las IPs de los servidores)."""
    global _COOKIES_NUBE
    if _COOKIES_NUBE is None:
        txt = os.environ.get("YT_COOKIES", "")
        b64 = os.environ.get("YT_COOKIES_B64", "").strip()
        if not txt.strip() and b64:
            try:
                import base64
                txt = base64.b64decode(b64).decode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                txt = ""
        txt = txt.strip()
        if len(txt) >= 2 and txt[0] in "\"'" and txt[-1] == txt[0]:
            txt = txt[1:-1].strip()   # pegado entre comillas
        if "\n" not in txt and "\\n" in txt:
            txt = txt.replace("\\r", "").replace("\\n", "\n")   # \n literal de una sola linea
        if txt.strip():
            p = Path(tempfile.gettempdir()) / "yt_cookies.txt"
            try:
                p.write_text(txt + ("" if txt.endswith("\n") else "\n"), encoding="utf-8")
                _COOKIES_NUBE = str(p)
            except OSError:
                _COOKIES_NUBE = ""
        else:
            _COOKIES_NUBE = ""
    return _COOKIES_NUBE or None


def _estado_cookies():
    """Para /api/health: cuantas lineas de cookies de YouTube llegan a la nube
    (0 = sin YT_COOKIES / YT_COOKIES_B64, o no se pudieron leer)."""
    ruta = _cookies_nube()
    if not ruta:
        return 0
    try:
        with open(ruta, encoding="utf-8", errors="replace") as fh:
            return sum(1 for ln in fh if ln.strip() and not ln.lstrip().startswith("#"))
    except OSError:
        return 0


def _zip_servidor_local():
    """ZIP con el servidor local (descargar_web.py + descargar_youtube.py +
    plantillas de app-download-youtube/servidor-local/) para el boton "Descargar servidor local"."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for nombre in ("descargar_web.py", "descargar_youtube.py"):
            z.write(ROOT / nombre, f"servidor-local/{nombre}")
        tpl = WEB_DIR / "servidor-local"
        if tpl.is_dir():
            for f in sorted(tpl.iterdir()):
                if f.is_file() and f.name not in ("descargar_web.py", "descargar_youtube.py"):
                    z.write(f, f"servidor-local/{f.name}")
        # la web en fuente: el servidor empaquetado sirve la interfaz en :8765
        for nombre in ("index.html", "styles.css", "app.js", "favicon.svg"):
            f = WEB_DIR / nombre
            if f.is_file():
                z.write(f, f"servidor-local/app-download-youtube/{nombre}")
    return buf.getvalue()


def _job_publico(job):
    d = dict(job)
    d.pop("cookies", None)
    return d


def _nuevo_job(url, modo, cookies):
    jid = uuid.uuid4().hex[:10]
    job = {
        "id": jid, "url": url, "modo": modo,
        "cookies": cookies or "",
        "estado": "en_cola", "intento": 0,
        "intentos": dy.REINTENTOS_POR_DEFECTO,
        "mensaje": "En cola...", "archivo": "", "titulo": "", "ruta": "",
        "error": "", "log": [], "creado": time.time(), "actualizado": time.time(),
    }
    with _lock:
        _jobs[jid] = job
        _orden.append(jid)
        while len(_orden) > MAX_JOBS:
            viejo = _orden.pop(0)
            jv = _jobs.pop(viejo, None)
            if NUBE and jv and jv.get("ruta"):
                try:  # en la nube, borra tambien el archivo viejo
                    os.remove(jv["ruta"])
                except OSError:
                    pass
    return job


def _log(jid, msg):
    s = " ".join(str(msg).split())
    if not s:
        return
    with _lock:
        j = _jobs.get(jid)
        if not j:
            return
        j["log"].append({"t": round(time.time() - j["creado"], 1), "m": s})
        j["log"] = j["log"][-120:]
        j["mensaje"] = s
        j["actualizado"] = time.time()
    print(f"[{jid}] {s}", flush=True)


def _worker():
    while True:
        jid = _cola.get()
        with _lock:
            job = _jobs.get(jid)
        if not job:
            continue
        try:
            _procesar(job)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        finally:
            _cola.task_done()


def _procesar(job):
    jid = job["id"]
    with _lock:
        job["estado"] = "descargando"
        job["mensaje"] = "Descargando..."
        job["actualizado"] = time.time()

    def al_reintentar(n, total):
        with _lock:
            job["intento"] = n
            job["intentos"] = total
            job["estado"] = "reintentando"
            job["actualizado"] = time.time()

    try:
        cookies = job["cookies"] or None
        if NUBE:
            cookies = _cookies_nube()   # ignora cookies de navegador (no hay)
        final = dy.descargar(
            job["url"], job["modo"],
            cajon=None,
            cookies=cookies,
            log=lambda m: _log(jid, m),
            al_reintentar=al_reintentar,
        )
        if final is None:
            raise RuntimeError("No se encontro el archivo descargado")
        with _lock:
            job["estado"] = "listo"
            job["archivo"] = final.name
            job["ruta"] = str(final)
            job["titulo"] = final.stem
            job["mensaje"] = f"Listo: {final.name}"
            job["actualizado"] = time.time()
        print(f"[{jid}] LISTO -> {final}", flush=True)
    except Exception as e:  # noqa: BLE001
        corto = dy._corto(str(e), 300)
        with _lock:
            job["estado"] = "error"
            job["error"] = corto
            job["mensaje"] = "Error: " + corto
            job["actualizado"] = time.time()
        print(f"[{jid}] ERROR: {corto}", flush=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "OldSchoolWeb/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):   # silencio (ya logueamos lo nuestro)
        pass

    # ---------- helpers ----------
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-API-Token")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Access-Control-Max-Age", "600")

    def _autorizado(self):
        """Si hay API_TOKEN, exige cabecera X-API-Token."""
        if not API_TOKEN:
            return True
        return self.headers.get("X-API-Token", "") == API_TOKEN

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _leer_json(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        data = self.rfile.read(n) if n else b"{}"
        try:
            obj = json.loads(data.decode("utf-8") or "{}")
            return obj if isinstance(obj, dict) else {}
        except Exception:  # noqa: BLE001
            return {}

    # ---------- OPTIONS (preflight CORS) ----------
    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ---------- GET ----------
    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/servidor-local.zip":
            datos = _zip_servidor_local()
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition",
                             'attachment; filename="servidor-local.zip"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(datos)))
            self.end_headers()
            self.wfile.write(datos)
            return
        if path == "/api/health":
            self._json({
                "ok": True, "app": APP_NOMBRE, "version": APP_VERSION,
                "yt_dlp": _version_ytdlp(),
                "reintentos": dy.REINTENTOS_POR_DEFECTO,
                "nube": NUBE, "auth": bool(API_TOKEN),
                "cookies": _estado_cookies() if NUBE else 0,
            })
            return
        if path == "/api/jobs" or path.startswith("/api/jobs/"):
            if not self._autorizado():
                self._json({"ok": False, "error": "token requerido (cabecera X-API-Token)"}, 401)
                return
            if path.startswith("/api/jobs/") and path.endswith("/archivo"):
                self._enviar_archivo(path.split("/")[3])
                return
            if path == "/api/jobs":
                with _lock:
                    self._json({"ok": True, "jobs": [_job_publico(j) for j in _jobs.values()]})
                return
            jid = path.rsplit("/", 1)[-1]
            with _lock:
                j = _jobs.get(jid)
                if j:
                    self._json({"ok": True, "job": _job_publico(j)})
                else:
                    self._json({"ok": False, "error": "job no encontrado"}, 404)
            return
        if path in ("", "/") and not (WEB_DIR / "index.html").is_file():
            self._raiz_api()
            return
        self._estatico(path)

    def _raiz_api(self):
        """GET / cuando no hay interfaz web (modo nube en Render): pagina simple
        de estado, para que la URL del backend no responda 404."""
        html = (
            "<!doctype html><html lang='es'><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<title>Download YouTube · API</title>"
            "<body style='font-family:system-ui,Segoe UI,Arial;background:#0f1115;"
            "color:#e6e8ee;padding:40px;line-height:1.5'>"
            "<h1 style='margin:0 0 8px'>Download YouTube · API en la nube</h1>"
            "<p>Este es el servidor de descargas (modo nube). La interfaz web es tu "
            "sitio de Netlify; aquí solo viven la API y <code>/api/health</code>.</p>"
            "<p>Estado: <a style='color:#8ab4ff' href='api/health'>/api/health</a></p>"
            "</body></html>"
        )
        body = html.encode("utf-8")
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _enviar_archivo(self, jid):
        """GET /api/jobs/<id>/archivo -> entrega el MP3/MP4 descargado (modo nube)."""
        with _lock:
            j = _jobs.get(jid)
        ruta = j.get("ruta") if j else ""
        if not ruta or j.get("estado") != "listo" or not os.path.isfile(ruta):
            self._json({"ok": False, "error": "archivo no disponible"}, 404)
            return
        p = Path(ruta)
        ctype = "audio/mpeg" if j.get("modo") == "mp3" else "video/mp4"
        try:
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Disposition",
                             "attachment; filename*=UTF-8''" + quote(p.name))
            self.send_header("Content-Length", str(p.stat().st_size))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            with open(p, "rb") as fh:
                shutil.copyfileobj(fh, self.wfile, length=256 * 1024)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _estatico(self, path):
        if path in ("", "/"):
            path = "/index.html"
        rel = path.lstrip("/")
        # no exponer carpetas internas de la web (node_modules, dist, etc.)
        primero = rel.replace("\\", "/").split("/", 1)[0]
        if primero in ("node_modules", "dist") or rel.startswith("."):
            self.send_error(404)
            return
        try:
            destino = (WEB_DIR / rel).resolve()
            destino.relative_to(WEB_DIR.resolve())
        except (ValueError, OSError):
            self.send_error(403)
            return
        if not destino.is_file():
            self.send_error(404)
            return
        ctype = mimetypes.guess_type(str(destino))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "image/svg+xml",
                                                    "application/json"):
            ctype += "; charset=utf-8"
        data = destino.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    # ---------- POST ----------
    def do_POST(self):
        path = urlparse(self.path).path
        if path != "/api/descargar":
            self._json({"ok": False, "error": "ruta no encontrada"}, 404)
            return
        if not self._autorizado():
            self._json({"ok": False, "error": "token requerido (cabecera X-API-Token)"}, 401)
            return
        data = self._leer_json()
        modo = str(data.get("modo") or "mp3").lower()
        if modo not in ("mp3", "mp4"):
            self._json({"ok": False, "error": "modo invalido (mp3 o mp4)"}, 400)
            return
        cookies = str(data.get("cookies") or "").strip() or None

        entradas = data.get("urls")
        if not isinstance(entradas, list):
            entradas = [data.get("url") or ""]
        urls = []
        for e in entradas:
            s = str(e or "").strip()
            if s and not s.startswith("#"):
                urls.append(s)
        if not urls:
            self._json({"ok": False, "error": "falta la URL o busqueda"}, 400)
            return

        jobs = []
        for u in urls[:MAX_LOTE]:
            j = _nuevo_job(u, modo, cookies)
            _cola.put(j["id"])
            jobs.append(_job_publico(j))
        self._json({"ok": True, "jobs": jobs})


def main():
    global NUBE, API_TOKEN
    ap = argparse.ArgumentParser(description="Servidor (local o nube) de Download YouTube")
    ap.add_argument("--host", default=None)
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--nube", action="store_true",
                    help="modo nube: descarga directa para el navegador (sin biblioteca ni cajones)")
    ap.add_argument("--token", default=None,
                    help="token para proteger la API (cabecera X-API-Token); o env API_TOKEN")
    args = ap.parse_args()

    if args.nube:
        NUBE = True
    if args.token is not None:
        API_TOKEN = args.token.strip()
    env_port = os.environ.get("PORT")
    port = args.port or (int(env_port) if env_port else 8765)
    host = args.host or ("0.0.0.0" if env_port else "127.0.0.1")

    for _ in range(WORKERS):
        threading.Thread(target=_worker, daemon=True).start()

    srv = ThreadingHTTPServer((host, port), Handler)
    print("=" * 64)
    print(f"  {APP_NOMBRE} · servidor {'NUBE (descarga directa)' if NUBE else 'local'}")
    print(f"  Escuchando: http://{host}:{port}/")
    if not NUBE:
        print(f"  Biblioteca: {ROOT}")
    print(f"  yt-dlp {_version_ytdlp()} · reintentos por descarga: {dy.REINTENTOS_POR_DEFECTO}"
          + (" · token requerido (X-API-Token)" if API_TOKEN else ""))
    if NUBE and (os.environ.get("YT_COOKIES", "").strip()
                 or os.environ.get("YT_COOKIES_B64", "").strip()):
        print("  cookies: YT_COOKIES / YT_COOKIES_B64 (cookies.txt de YouTube)")
    print("  Ctrl+C para parar.")
    print("=" * 64, flush=True)
    if not args.no_browser and host in ("127.0.0.1", "localhost"):
        threading.Timer(0.8, lambda: webbrowser.open(f"http://{host}:{port}/")).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nHasta pronto.")
        srv.shutdown()


if __name__ == "__main__":
    main()
