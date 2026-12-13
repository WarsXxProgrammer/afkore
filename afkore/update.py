"""Actualizaciones: compara la versión con la del repositorio de GitHub y, si hay
una nueva, descarga solo los archivos de la app (no el Python de runtime\\)."""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from . import core

REPO = "WarsXxProgrammer/afkore"
VERSION_URL = f"https://raw.githubusercontent.com/{REPO}/main/version.json"
ZIP_URL = f"https://github.com/{REPO}/archive/refs/heads/main.zip"
# Solo se sustituyen estas rutas; config.json y las zonas del usuario no se tocan.
APP_PARTS = ("Afkore.pyw", "version.json", "afkore/", "assets/")


def local_version():
    try:
        return json.loads((core.BASE / "version.json").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return "0"


def _vt(v):
    return tuple(int(x) for x in str(v).split(".") if x.isdigit())


def _curl(url, limit, timeout):
    """Descarga con el curl.exe de Windows (usa los certificados de Windows y, si falta
    alguno, Windows lo consigue solo; el Python de la app no puede hacerlo)."""
    exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
    if not exe.exists():
        return None
    r = subprocess.run([str(exe), "-sSfL", "--max-time", str(timeout), "--max-filesize", str(limit),
                        "-H", "User-Agent: afkore-updater", url],
                       capture_output=True, creationflags=0x08000000)  # sin ventana
    return r.stdout if r.returncode == 0 else None


def _get(url, limit, timeout):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "afkore-updater", "Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read(limit + 1)
    except Exception:
        data = _curl(url, limit, timeout)
        if data is None:
            raise
    if len(data) > limit:
        raise ValueError("descarga demasiado grande")
    return data


def check():
    """Devuelve {"version", "notes"} si hay una versión más nueva; si no, None."""
    try:
        info = json.loads(_get(VERSION_URL, 64 * 1024, 5))
        if _vt(info.get("version", "0")) > _vt(local_version()):
            return info
    except Exception:  # noqa: BLE001  (sin internet o sin repo: no pasa nada)
        pass
    return None


def apply():
    """Descarga e instala la versión nueva encima de la actual."""
    data = _get(ZIP_URL, 40 * 1024 * 1024, 30)
    base = core.BASE.resolve()
    with zipfile.ZipFile(io.BytesIO(data)) as z, tempfile.TemporaryDirectory() as tmp:
        names = [n for n in z.namelist() if not n.endswith("/")]
        root = names[0].split("/", 1)[0] + "/"
        files = []
        for n in names:
            rel = n[len(root):] if n.startswith(root) else ""
            if not rel or not any(rel == p or (p.endswith("/") and rel.startswith(p)) for p in APP_PARTS):
                continue
            target = (base / rel).resolve()
            if base not in target.parents:  # nunca fuera de la carpeta de la app
                continue
            staged = Path(tmp) / rel
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_bytes(z.read(n))
            files.append((staged, target))
        if not any(t.name == "Afkore.pyw" for _, t in files):
            raise ValueError("la descarga no contiene la app")
        for staged, target in files:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(staged, target)
