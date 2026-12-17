from __future__ import annotations

import hashlib
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

IGNORED_NAMES = {
    "mapping.yaml",
    ".ds_store",
    "thumbs.db",
}
IGNORED_SUFFIXES = {
    ".tmp", ".part", ".bak", ".log", ".dmp", ".core", ".crash", ".stackdump",
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".ico",
}
IGNORED_DIRS = {
    "cache", "cachedshaders", "crashes", "crash", "logs", "log", "shadercache",
}


def _eligible(path: Path, game_root: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    rel = path.relative_to(game_root)
    if any(part.lower() in IGNORED_DIRS or part.startswith(".") for part in rel.parts[:-1]):
        return False
    if path.name.lower() in IGNORED_NAMES or path.suffix.lower() in IGNORED_SUFFIXES:
        return False
    if path.suffix.lower() == ".zip":
        return False
    return True


def _directory_hash(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if _eligible(p, root)):
        rel = path.relative_to(root).as_posix()
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(chunk)
        digest.update(b"\0")
    return digest.hexdigest()


def _safe_zip_name(game_name: str) -> str:
    import re

    cleaned = re.sub(r'[<>:"/\\|?*]', "_", game_name.strip())
    return cleaned.rstrip(" .") or "game"


class Command(BaseCommand):
    help = (
        "Empacota pastas PC legadas em ZIPs versionados e remove apenas os arquivos "
        "legados após validar a extração. Use --dry-run primeiro."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Apenas listar migrações possíveis.")
        parser.add_argument("--confirm", action="store_true", help="Confirma empacotar e limpar arquivos legados.")

    def handle(self, *args, **options):
        root = Path(settings.SAVES_ROOT).resolve() / "pc"
        if not root.is_dir():
            raise CommandError(f"Diretório PC não encontrado: {root}")
        if not options["dry_run"] and not options["confirm"]:
            raise CommandError("Execute com --dry-run primeiro; para aplicar use --confirm.")

        migrated = 0
        for game_root in sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name.lower()):
            if game_root.name.startswith("."):
                continue
            candidates = [p for p in sorted(game_root.rglob("*")) if _eligible(p, game_root)]
            if not candidates:
                continue

            existing_zips = [p for p in game_root.glob("*.zip") if p.is_file()]
            eligible_bytes = sum(p.stat().st_size for p in candidates)
            prefix = "[DRY-RUN] " if options["dry_run"] else ""
            self.stdout.write(
                f"{prefix}PC {game_root.name}: {len(candidates)} arquivo(s) legado(s), "
                f"{eligible_bytes} bytes, {len(existing_zips)} ZIP(s) já presente(s)."
            )

            if options["dry_run"]:
                continue

            legacy_hash = _directory_hash(game_root)
            stamp = datetime.now().strftime("%d-%m-%Y_%H-%M-%S")
            safe_name = _safe_zip_name(game_root.name)
            zip_name = f"{safe_name}_{stamp}.zip"
            zip_path = game_root / zip_name

            if zip_path.exists():
                raise CommandError(f"Nome de ZIP já existe: {zip_path}")

            with tempfile.TemporaryDirectory(prefix="memcard-pc-migrate-") as tmp:
                verify_root = Path(tmp) / "verify"
                verify_root.mkdir()
                with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                    for path in candidates:
                        archive.write(path, path.relative_to(game_root).as_posix())
                with zipfile.ZipFile(zip_path, "r") as archive:
                    bad = archive.testzip()
                    if bad:
                        zip_path.unlink(missing_ok=True)
                        raise CommandError(f"ZIP criado está corrompido: {bad}")
                    archive.extractall(verify_root)
                if _directory_hash(verify_root) != legacy_hash:
                    zip_path.unlink(missing_ok=True)
                    raise CommandError(
                        f"Migração não passou na validação de integridade; {game_root.name} foi preservado."
                    )

            removed = 0
            for path in sorted(game_root.rglob("*"), reverse=True):
                if path == zip_path:
                    continue
                if path.is_symlink():
                    continue
                if path.is_file() and not path.name.lower().endswith(".zip"):
                    path.unlink(missing_ok=True)
                    removed += 1
                elif path.is_dir():
                    try:
                        path.rmdir()
                    except OSError:
                        pass

            migrated += 1
            self.stdout.write(
                self.style.SUCCESS(
                    f"Migrado PC {game_root.name}: {removed} arquivo(s) legado(s) removidos; "
                    f"ZIP {zip_name}."
                )
            )

        if options["dry_run"]:
            self.stdout.write("Nenhum arquivo foi alterado (dry-run).")
        else:
            self.stdout.write(self.style.SUCCESS(f"Migração concluída: {migrated} jogo(s)."))
