# -*- coding: utf-8 -*-
"""
DESCARGADOR DE YOUTUBE -> MP3 o MP4

Modo interactivo (lo mas facil):
    python descargar_youtube.py
    -> pide la URL de YouTube, te pregunta MP3 o MP4 y descarga.

Tambien por linea de comandos:
    python descargar_youtube.py "https://www.youtube.com/watch?v=XXXX" mp3
    python descargar_youtube.py "https://www.youtube.com/watch?v=XXXX" mp4
    python descargar_youtube.py "Daddy Yankee - Gasolina" mp3        (busca en YouTube y baja el 1er resultado)
    python descargar_youtube.py "URL" mp3 --cajon 1                  (lo manda directo al cajon 1)
    python descargar_youtube.py --lista _FALTANTES_BAILABLES.txt mp3 (descarga en tanda una lista "Artista - Cancion" por linea)
    python descargar_youtube.py "URL" mp3 --cookies chrome           (si YouTube pide verificacion / 403)
    python descargar_youtube.py "URL" mp3 --reintentos 8             (cuantos intentos ante 403 / red)

Si YouTube responde "HTTP Error 403: Forbidden" (unable to download video data)
reintenta solo: rota el cliente de YouTube (web_safari, tv, ios, android_vr...)
y espera entre intentos. Si persiste, usar --cookies chrome (o edge/firefox).

Los MP3 se guardan en la carpeta _DESCARGAS (o en el cajon que elijas) con
nombre "Artista - Titulo.mp3" y etiquetas ID3 Title/Artist.
Los MP4 se guardan en _DESCARGAS con la mejor calidad hasta 1080p.
Version web: python descargar_web.py (sirve la carpeta web/ + API local).

Requiere: yt-dlp, imageio-ffmpeg (y mutagen para las etiquetas).
    pip install yt-dlp imageio-ffmpeg mutagen

Aviso: descarga solo contenido que tengas derecho a descargar (uso personal).
"""
import csv
import os
import re
import shutil
import sys
import time
from pathlib import Path

try:
    import yt_dlp
    import imageio_ffmpeg
    from mutagen.id3 import ID3, TIT2, TPE1, TCON, ID3NoHeaderError
    from mutagen.mp3 import MP3
except ImportError as e:
    print("Faltan dependencias:", e)
    print("Instala con:  pip install yt-dlp imageio-ffmpeg mutagen")
    sys.exit(1)

ROOT = Path(__file__).resolve().parent
DESCARGAS = ROOT / "_DESCARGAS"
CSV_MAPA = ROOT / "_MAPA_ORGANIZACION.csv"
PLAYLISTS = ROOT / "_PLAYLISTS_M3U"
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
MAX_ALTURA_MP4 = 1080  # calidad maxima de video para MP4

CAJONES = {
    "1": "01_PERREO_Y_FIESTA",
    "2": "02_ROMANTICAS_Y_AMOR",
    "3": "03_DESAMOR_Y_DESPECHO",
    "4": "04_EXPLICITAS_Y_SEXO",
    "5": "05_CALLE_Y_UNDERGROUND",
    "6": "06_PERREO_VIOLENTO",
    "7": "08_TECHNO",            # cajon por genero: techno / dance 90s
    "8": "09_BALADAS_EN_INGLES",
    "9": "10_ROCK_EN_INGLES",
    "10": "11_DISCO_FUNK",
    "11": "12_METAL_EN_INGLES",
}
GENRES = {
    "01_PERREO_Y_FIESTA": "Old School - Perreo y Fiesta",
    "02_ROMANTICAS_Y_AMOR": "Old School - Romanticas y Amor",
    "03_DESAMOR_Y_DESPECHO": "Old School - Desamor y Despecho",
    "04_EXPLICITAS_Y_SEXO": "Old School - Explicitas y Sexo",
    "05_CALLE_Y_UNDERGROUND": "Old School - Calle y Underground",
    "06_PERREO_VIOLENTO": "Old School - Perreo Violento",
    "08_TECHNO": "Techno",       # cajones por genero
    "09_BALADAS_EN_INGLES": "Baladas en Inglés",
    "10_ROCK_EN_INGLES": "Rock en Inglés",
    "11_DISCO_FUNK": "Disco y Funk",
    "12_METAL_EN_INGLES": "Metal en Inglés",
}

# palabras que delatan "relleno" de titulo de YouTube
_RELLENO = ("official", "oficial", "video", "audio", "lyric", "letra",
            "visualizer", "visualiser", "hd", "hq", "4k", "en vivo", "live",
            "subtitulado", "clip", "full", "completo")

# --- reintentos ante "HTTP Error 403: Forbidden" / unable to download video data ---
# intento 1 = cliente por defecto de yt-dlp; luego se rota el cliente de YouTube
_CLIENTES_YT = [None, "web_safari", "tv", "tv_simply", "ios", "android_vr",
                "mweb", "web_embedded"]
_ESPERAS_REINTENTO = [2, 4, 8, 12, 15, 20, 25]      # segundos entre intentos
REINTENTOS_POR_DEFECTO = 6
_RE_INTENTABLE = re.compile(
    r"403|forbidden|unable to download video data|429|too many requests|"
    r"timed? ?out|timeout|temporar|connection (?:reset|refused|aborted)|"
    r"remote end closed|reset by peer|sign in|not a bot|bot check|"
    r"unable to download|http error 5\d\d|service unavailable|"
    r"try again|try later|econn|eai_again|fragment|urlopen error|getaddrinfo|"
    r"name or service not known|network is unreachable|no route to host|"
    r"broken pipe|ssl|"
    # errores que dependen del cliente de YouTube elegido: conviene probar el siguiente
    r"requested format is not available|no video formats|no player url|"
    r"player response|unable to extract", re.I)
_NO_REINTENTABLE = re.compile(
    r"video unavailable|this video (?:is )?(?:not available|unavailable|has been removed)|"
    r"private video|members[- ]only|age[- ]restricted|inappropriate|"
    r"copyright|confirm your age|is not a valid url|unsupported url|"
    r"playlist does not exist", re.I)


def _corto(msg, n=170):
    """Resumen de una linea de un mensaje de error."""
    s = re.sub(r"\s+", " ", str(msg)).replace("ERROR: ", "").strip()
    return s if len(s) <= n else s[: n - 1] + "..."


def _es_error_reintentable(msg: str) -> bool:
    """True si el error de yt-dlp vale la pena reintentar (403, red, bot...)."""
    if _NO_REINTENTABLE.search(msg or ""):
        return False
    return bool(_RE_INTENTABLE.search(msg or ""))


def _limpiar_titulo(t: str) -> str:
    """Quita '(Official Video)', '[Audio]', '(Letra)', etc. Conserva '(Remix)'."""
    def repl(m):
        s = m.group(0).lower()
        if "remix" in s:
            return " (Remix) "
        if any(k in s for k in _RELLENO):
            return " "
        return m.group(0)
    t = re.sub(r"[\(\[][^\)\]]*[\)\]]", repl, t or "")
    return re.sub(r"\s+", " ", t).strip()


def _sanear(nombre: str) -> str:
    """Quita caracteres invalidos de Windows."""
    nombre = re.sub(r'[\\/:*?"<>|]', "", nombre)
    return re.sub(r"\s+", " ", nombre).strip().rstrip(".")


def _artista_titulo(info):
    """Saca (artista, titulo) de los metadatos del video."""
    crudo = info.get("title") or "Sin titulo"
    titulo = _limpiar_titulo(crudo)
    artist = (info.get("artist") or info.get("creator") or "").strip()
    track = (info.get("track") or "").strip()
    if artist and track:
        return _sanear(artist), _sanear(_limpiar_titulo(track))
    if " - " in titulo:
        a, t = titulo.split(" - ", 1)
        if a.strip() and t.strip():
            return _sanear(a), _sanear(t)
    if artist:
        return _sanear(artist), _sanear(titulo)
    return "", _sanear(titulo)


def _opciones(modo: str, carpeta: Path, cliente: str | None = None,
              cookies: str | None = None):
    o = {
        "outtmpl": str(carpeta / "%(title)s.%(ext)s"),
        "windowsfilenames": True,
        "noplaylist": True,
        "ffmpeg_location": FFMPEG,
        "no_warnings": True,
        "color": "never",   # sin codigos ANSI: los errores salen limpios en la web
        "retries": 5,
        "fragment_retries": 5,
        "extractor_retries": 3,
        "file_access_retries": 3,
        "socket_timeout": 30,
    }
    if cliente:
        o["extractor_args"] = {"youtube": {"player_client": [cliente]}}
    if cookies:
        # nombre de navegador (chrome/edge/firefox) o ruta a un cookies.txt
        if os.path.isfile(cookies) or cookies.lower().endswith(".txt"):
            o["cookiefile"] = cookies
        else:
            o["cookiesfrombrowser"] = (cookies,)
    if modo == "mp3":
        o.update({
            "format": "bestaudio/best",
            "postprocessors": [
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
                 "preferredquality": "320"},
                {"key": "FFmpegMetadata"},
                {"key": "EmbedThumbnail"},
            ],
            "writethumbnail": True,
        })
    else:  # mp4
        o.update({
            "format": (
                f"bestvideo[height<={MAX_ALTURA_MP4}][ext=mp4]+bestaudio[ext=m4a]/"
                f"bestvideo[height<={MAX_ALTURA_MP4}]+bestaudio/"
                f"best[height<={MAX_ALTURA_MP4}]/best"
            ),
            "merge_output_format": "mp4",
            "postprocessors": [{"key": "FFmpegMetadata"}],
        })
    return o


def _cookies_legibles(modo: str, cookies: str | None, log) -> str | None:
    """Devuelve `cookies` si yt-dlp puede leerlas. Si no (navegador abierto,
    cifrado, sin perfil...), avisa y devuelve None para descargar sin ellas."""
    if not cookies:
        return None
    try:
        with yt_dlp.YoutubeDL(_opciones(modo, DESCARGAS, cookies=cookies)) as ydl:
            ydl.cookiejar   # las lee ahora, sin tocar la red
    except Exception:  # noqa: BLE001
        log(f"   No pude leer las cookies ({cookies}) -> sigo sin cookies")
        return None
    return cookies


def _ruta_final(info, carpeta: Path):
    """Adivina la ruta del archivo final que dejo yt-dlp."""
    for rd in info.get("requested_downloads") or []:
        p = rd.get("filepath")
        if p and os.path.exists(p):
            return Path(p)
    p = info.get("filepath") or info.get("_filename")
    if p and os.path.exists(p):
        return Path(p)
    # ultimo recurso: el archivo mas reciente de la carpeta
    archivos = [f for f in carpeta.iterdir() if f.is_file()]
    if archivos:
        return max(archivos, key=lambda f: f.stat().st_mtime)
    return None


def _nombre_unico(destino: Path) -> Path:
    if not destino.exists():
        return destino
    i = 2
    while True:
        alt = destino.with_name(f"{destino.stem} ({i}){destino.suffix}")
        if not alt.exists():
            return alt
        i += 1


def _etiquetar_mp3(path: Path, artista: str, titulo: str, genero: str | None = None):
    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        tags = ID3()
    if titulo:
        tags.add(TIT2(encoding=3, text=titulo))
    if artista:
        tags.add(TPE1(encoding=3, text=artista))
    if genero:
        tags.add(TCON(encoding=3, text=genero))
    tags.save(path, v2_version=3)


def _registrar_en_mapa(carpeta: str, archivo: str, artista: str, titulo: str, genero: str):
    """Agrega la fila al _MAPA_ORGANIZACION.csv y actualiza la playlist del cajon."""
    duracion = bitrate = ""
    try:
        m = MP3(ROOT / carpeta / archivo)
        duracion = round(m.info.length)
        bitrate = round(m.info.bitrate / 1000)
    except Exception:
        pass
    fila = [carpeta, archivo, artista, titulo, genero, duracion, bitrate, ""]
    existe = False
    if CSV_MAPA.exists():
        with open(CSV_MAPA, newline="", encoding="utf-8-sig") as fh:
            for r in csv.reader(fh, delimiter=";"):
                if len(r) > 1 and r[1] == archivo:
                    existe = True
                    break
        if not existe:
            with open(CSV_MAPA, "a", newline="", encoding="utf-8-sig") as fh:
                csv.writer(fh, delimiter=";").writerow(fila)
    # regenerar el .m3u del cajon desde el CSV
    if CSV_MAPA.exists() and PLAYLISTS.exists():
        rows = list(csv.DictReader(open(CSV_MAPA, encoding="utf-8-sig"), delimiter=";"))
        items = [r for r in rows if r.get("carpeta") == carpeta]
        lineas = ["#EXTM3U", f"#PLAYLIST {carpeta}"]
        for r in sorted(items, key=lambda x: x["archivo"].lower()):
            lineas.append(f"#EXTINF:{r.get('duracion_seg') or '-1'},{r.get('artista','')} - {r.get('titulo','')}")
            lineas.append(os.path.join("..", carpeta, r["archivo"]))
        (PLAYLISTS / f"{carpeta}.m3u").write_text("\n".join(lineas) + "\n", encoding="utf-8-sig")


def descargar(url_o_busqueda: str, modo: str, cajon: str | None = None,
              preguntar_cajon: bool = False, cookies: str | None = None,
              reintentos: int | None = None, log=None, al_reintentar=None):
    """Descarga una URL (o el 1er resultado de una busqueda). Devuelve la ruta final.

    Si YouTube responde 403 Forbidden / unable to download video data (o un error
    de red), reintenta solo: rota el cliente de YouTube (web_safari, tv, ios,
    android_vr...) y espera entre intentos.
      cookies:        nombre de navegador (chrome/edge/firefox) o ruta a cookies.txt;
                      si no se pueden leer, descarga sin ellas
      reintentos:     cuantos intentos en total (por defecto REINTENTOS_POR_DEFECTO)
      log(msg):       callback opcional para los mensajes
      al_reintentar(intento, total): callback opcional cuando va a reintentar
    """
    if log is None:
        log = print
    if modo not in ("mp3", "mp4"):
        raise ValueError("modo debe ser 'mp3' o 'mp4'")

    DESCARGAS.mkdir(exist_ok=True)
    es_url = url_o_busqueda.lower().startswith(("http://", "https://", "www."))
    url = url_o_busqueda if es_url else f"ytsearch1:{url_o_busqueda}"
    intentos = max(1, int(reintentos or REINTENTOS_POR_DEFECTO))

    log(f"\n>> Descargando ({modo.upper()}): {url_o_busqueda}")
    cookies = _cookies_legibles(modo, cookies, log)
    info = None
    for n in range(1, intentos + 1):
        cliente = _CLIENTES_YT[(n - 1) % len(_CLIENTES_YT)]
        try:
            with yt_dlp.YoutubeDL(_opciones(modo, DESCARGAS, cliente=cliente,
                                            cookies=cookies)) as ydl:
                info = ydl.extract_info(url, download=True)
            break
        except yt_dlp.utils.DownloadError as e:
            msg = str(e)
            if n >= intentos or not _es_error_reintentable(msg):
                raise
            espera = _ESPERAS_REINTENTO[min(n - 1, len(_ESPERAS_REINTENTO) - 1)]
            if al_reintentar:
                al_reintentar(n, intentos)
            log(f"   Intento {n}/{intentos} fallo ({_corto(msg)})"
                + (f" [cliente: {cliente}]" if cliente else "")
                + f" -> reintento en {espera}s")
            time.sleep(espera)
    if "entries" in info:
        info = info["entries"][0]

    final = _ruta_final(info, DESCARGAS)
    if not final or not final.exists():
        log("No se encontro el archivo descargado.")
        return None

    artista, titulo = _artista_titulo(info)
    ext = "mp3" if modo == "mp3" else "mp4"
    base = f"{artista} - {titulo}" if artista else titulo
    destino = DESCARGAS / f"{_sanear(base)}.{ext}"
    if final.name != destino.name:
        destino = _nombre_unico(destino)
        final.rename(destino)
    final = destino

    if modo == "mp3":
        _etiquetar_mp3(final, artista, titulo)

    # mover a cajon si corresponde
    if modo == "mp3" and cajon:
        cajon = CAJONES.get(cajon, cajon)
        if cajon in GENRES:
            carpeta = ROOT / cajon
            carpeta.mkdir(exist_ok=True)
            movido = _nombre_unico(carpeta / final.name)
            shutil.move(str(final), str(movido))
            _etiquetar_mp3(movido, artista, titulo, GENRES[cajon])
            _registrar_en_mapa(cajon, movido.name, artista, titulo, GENRES[cajon])
            log(f"   Guardado en cajon {cajon}: {movido.name}")
            return movido
        log(f"   (cajon '{cajon}' no existe; queda en _DESCARGAS)")

    log(f"   LISTO: {final}")
    return final


def _preguntar_modo() -> str:
    while True:
        r = input("¿Qué quieres descargar?  [1] MP3 (audio)   [2] MP4 (video): ").strip().lower()
        if r in ("1", "mp3"):
            return "mp3"
        if r in ("2", "mp4"):
            return "mp4"
        print("   Escribe 1 o 2.")


def _preguntar_cajon() -> str | None:
    print("\n¿A qué cajón lo mando?")
    print("   0) dejarlo en _DESCARGAS (lo clasificas luego)")
    print("   1) 01_PERREO_Y_FIESTA")
    print("   2) 02_ROMANTICAS_Y_AMOR")
    print("   3) 03_DESAMOR_Y_DESPECHO")
    print("   4) 04_EXPLICITAS_Y_SEXO")
    print("   5) 05_CALLE_Y_UNDERGROUND")
    print("   6) 06_PERREO_VIOLENTO")
    print("   7) 08_TECHNO  (techno / dance 90s - cajon por genero)")
    print("   8) 09_BALADAS_EN_INGLES  (baladas y clásicos en inglés)")
    print("   9) 10_ROCK_EN_INGLES")
    print("  10) 11_DISCO_FUNK  (disco / funk 70s-80s)")
    print("  11) 12_METAL_EN_INGLES  (metal / hard rock)")
    r = input("Elige [0-11] (Enter = 0): ").strip()
    return CAJONES.get(r) if r in CAJONES else None


def menu():
    print("=" * 60)
    print("   DESCARGADOR YOUTUBE  ->  MP3 / MP4")
    print("=" * 60)
    while True:
        url = input("\nPega la URL de YouTube (o escribe una búsqueda): ").strip().strip('"')
        if not url:
            print("No escribiste nada.")
            continue
        modo = _preguntar_modo()
        try:
            final = descargar(url, modo)
        except yt_dlp.utils.DownloadError as e:
            msg = str(e)
            print("\nERROR al descargar:", msg[:300])
            if _es_error_reintentable(msg):
                print("YouTube respondio con error de acceso (403 / verificacion). "
                      "Prueba:  python descargar_youtube.py \"URL\" mp3 --cookies chrome")
            continue
        except Exception as e:
            print("\nERROR:", type(e).__name__, e)
            continue
        if final and modo == "mp3":
            cajon = _preguntar_cajon()
            if cajon:
                _mover_a_cajon(final, cajon)
        if input("\n¿Descargar otra? [s/N]: ").strip().lower() != "s":
            break
    print("\nListo. Hasta pronto.")


def _mover_a_cajon(final: Path, cajon: str):
    """Mueve un MP3 que quedo en _DESCARGAS a un cajon y lo etiqueta."""
    try:
        tags = ID3(final)
        artista = str(tags.get("TPE1", "")) or ""
        titulo = str(tags.get("TIT2", "")) or final.stem
    except Exception:
        artista, titulo = "", final.stem
    carpeta = ROOT / cajon
    carpeta.mkdir(exist_ok=True)
    movido = _nombre_unico(carpeta / final.name)
    shutil.move(str(final), str(movido))
    _etiquetar_mp3(movido, artista, titulo, GENRES[cajon])
    _registrar_en_mapa(cajon, movido.name, artista, titulo, GENRES[cajon])
    print(f"   Movido al cajon {cajon}: {movido.name}")


def main():
    args = sys.argv[1:]
    if args and args[0] in ("-h", "--help"):
        print(__doc__)
        return
    modo = None
    cajon = None
    cookies = None
    reintentos = None
    urls = []
    i = 0
    while i < len(args):
        a = args[i]
        if a.lower() in ("mp3", "mp4"):
            modo = a.lower()
        elif a == "--cajon" and i + 1 < len(args):
            cajon = args[i + 1]
            i += 1
        elif a == "--cookies" and i + 1 < len(args):
            cookies = args[i + 1]
            i += 1
        elif a == "--reintentos" and i + 1 < len(args):
            try:
                reintentos = int(args[i + 1])
            except ValueError:
                pass
            i += 1
        elif a == "--lista" and i + 1 < len(args):
            with open(args[i + 1], encoding="utf-8-sig") as fh:
                for line in fh:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        urls.append(line)
            i += 1
        else:
            urls.append(a)
        i += 1

    if not urls:
        menu()
        return

    if not modo:
        modo = _preguntar_modo()
    for u in urls:
        try:
            descargar(u, modo, cajon, cookies=cookies, reintentos=reintentos)
        except yt_dlp.utils.DownloadError as e:
            msg = str(e)
            print("ERROR:", msg[:300])
            if _es_error_reintentable(msg):
                print("   (se agotaron los reintentos; prueba:  python descargar_youtube.py \"URL\" mp3 --cookies chrome)")
        except Exception as e:
            print("ERROR:", type(e).__name__, e)


if __name__ == "__main__":
    main()
