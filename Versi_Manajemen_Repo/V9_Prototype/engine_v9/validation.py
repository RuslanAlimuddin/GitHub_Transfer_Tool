"""Validasi nama branch Git dan path portable untuk operasi lokal/repository."""
from __future__ import annotations
import re
import unicodedata
from .contracts import ContractError

_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

def validate_branch_name(name: str) -> str:
    """Validasi aturan git-check-ref-format untuk nama branch pendek."""
    if not isinstance(name, str) or not name or name.startswith("-"):
        raise ContractError("Nama branch kosong atau tidak valid.")
    if name.startswith("/") or name.endswith("/") or name.endswith("."):
        raise ContractError("Nama branch tidak boleh diawali/diakhiri slash atau titik.")
    if "//" in name or ".." in name or "@{" in name or _CONTROL.search(name):
        raise ContractError("Nama branch mengandung pola yang dilarang Git.")
    if any(ch in name for ch in " ~^:?*[\\\\"):
        raise ContractError("Nama branch mengandung karakter yang dilarang Git.")
    if any(part.startswith(".") or part.endswith(".lock") for part in name.split("/")):
        raise ContractError("Segmen branch tidak boleh diawali titik atau berakhiran .lock.")
    if name == "@":
        raise ContractError("Nama branch @ tidak diizinkan.")
    return name

def validate_repository_path(path: str) -> str:
    """Validasi path relatif POSIX sekaligus aman untuk nama file Windows."""
    if not isinstance(path, str) or not path or path.startswith("/") or path.endswith("/"):
        raise ContractError("Path harus berupa path relatif yang tidak kosong.")
    if "\\" in path or _CONTROL.search(path):
        raise ContractError("Path mengandung backslash atau karakter kontrol.")
    parts = path.split("/")
    for part in parts:
        if part in {"", ".", ".."}:
            raise ContractError("Path mengandung segmen kosong, . atau ..")
        if part.endswith((" ", ".")):
            raise ContractError("Nama path tidak boleh diakhiri spasi atau titik.")
        if any(ch in part for ch in '<>:"|?*'):
            raise ContractError("Nama path mengandung karakter yang tidak portable.")
        stem = part.split(".", 1)[0].upper()
        if stem in _WINDOWS_RESERVED:
            raise ContractError(f"Nama path menggunakan nama perangkat Windows terlarang: {part}")
    return path


def repository_path_collision_key(path: str) -> str:
    """Kunci konservatif untuk collision lintas filesystem (NFC + casefold)."""
    validate_repository_path(path)
    normalized = unicodedata.normalize("NFC", path)
    return unicodedata.normalize("NFC", normalized.casefold())


def validate_path_set_no_collisions(paths, label: str = "Path") -> None:
    """Tolak nama ekuivalen lintas kapitalisasi/Unicode dan file-vs-folder prefix."""
    keyed = [(repository_path_collision_key(path), path) for path in paths]
    seen = {}
    for key, original in keyed:
        if key in seen:
            raise ContractError(
                f"{label} bertabrakan setelah normalisasi Unicode/case-insensitive: "
                f"{seen[key]!r} dan {original!r}"
            )
        seen[key] = original

    ordered = sorted(seen)
    for index, key in enumerate(ordered[:-1]):
        next_key = ordered[index + 1]
        if next_key.startswith(key + "/"):
            raise ContractError(
                f"{label} bertabrakan sebagai file dan folder: "
                f"{seen[key]!r} dan {seen[next_key]!r}"
            )
