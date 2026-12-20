from __future__ import annotations

import importlib.util
import struct
import sys
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace

from django.test import SimpleTestCase


def _load_switch_pc_sync():
    script = Path(__file__).resolve().parents[2] / "scripts" / "switch-pc-sync.py"
    spec = importlib.util.spec_from_file_location("switch_pc_sync_test_mod", script)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_nx_meta(title_id_hex: str) -> bytes:
    header = struct.pack("<4sBQ", b"JKSV", 1, int(title_id_hex, 16))
    return header + b"\x00" * 32


class SwitchPcSyncDiscoveryTests(SimpleTestCase):
    def test_discover_emulator_games_falls_back_to_older_non_pc_zip(self):
        mod = _load_switch_pc_sync()
        title_id = "0100152000022000"  # Mario Kart 8 Deluxe

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            emu_root = root / "eden" / "nand" / "user" / "save" / "0000000000000000"
            prof_dir = emu_root / "00112233445566778899AABBCCDDEEFF"
            game_dir = prof_dir / title_id
            game_dir.mkdir(parents=True)
            state_dir = root / "state"
            state_dir.mkdir()

            zips_dir = root / "remote"
            zips_dir.mkdir()
            older_switch_zip = zips_dir / "Daniel - 2026-12-10.zip"
            with zipfile.ZipFile(older_switch_zip, "w") as zf:
                zf.writestr(".nx_save_meta.bin", _make_nx_meta(title_id))
                zf.writestr("userdata.dat", b"save")

            newer_pc_zip = zips_dir / "PC - Daniel.zip"
            with zipfile.ZipFile(newer_pc_zip, "w") as zf:
                zf.writestr("userdata.dat", b"pc-save")

            class FakeBackend:
                def list_folders(self):
                    return ["Mario Kart 8 Deluxe"]

                def list_zips(self, _folder):
                    return [
                        SimpleNamespace(name=older_switch_zip.name),
                        SimpleNamespace(name=newer_pc_zip.name),
                    ]

                def download_file(self, _folder, name, dest: Path):
                    dest.write_bytes((zips_dir / name).read_bytes())

            config = mod.SyncConfig(
                remote="memcard-jksv:",
                state_dir=state_dir,
                pc_prefix="PC - ",
                games=(),
                emulator_save_roots=(
                    mod.EmulatorSaveRoot(
                        name="Eden",
                        root_dir=emu_root,
                        process_names=("eden",),
                        create_missing=True,
                        enabled=True,
                    ),
                ),
            )
            state: dict = {}
            errors: list[str] = []
            discovered = mod.discover_emulator_games(
                config, FakeBackend(), state, errors=errors
            )

            self.assertEqual(errors, [])
            self.assertEqual(len(discovered), 1)
            self.assertEqual(discovered[0].jksv_folder, "Mario Kart 8 Deluxe")
            self.assertEqual(discovered[0].local_dir, game_dir)
            self.assertEqual(state["title_ids"]["Mario Kart 8 Deluxe"], title_id)

    def test_discover_emulator_games_records_connection_errors(self):
        mod = _load_switch_pc_sync()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            emu_root = root / "eden"
            emu_root.mkdir()
            state_dir = root / "state"
            state_dir.mkdir()

            class FailingBackend:
                def list_folders(self):
                    raise RuntimeError("dial tcp 192.168.0.81:8083: connect: connection refused")

            config = mod.SyncConfig(
                remote="memcard-jksv:",
                state_dir=state_dir,
                pc_prefix="PC - ",
                games=(),
                emulator_save_roots=(
                    mod.EmulatorSaveRoot(
                        name="Eden",
                        root_dir=emu_root,
                        process_names=("eden",),
                        create_missing=True,
                        enabled=True,
                    ),
                ),
            )
            errors: list[str] = []
            discovered = mod.discover_emulator_games(
                config, FailingBackend(), {}, errors=errors
            )

            self.assertEqual(discovered, [])
            self.assertEqual(len(errors), 1)
            self.assertIn("connection refused", errors[0])

    def test_recomp_targeted_discovery_and_profile_force_pull_override_synthetic_emulator(self):
        mod = _load_switch_pc_sync()
        title_id = "0100000000010000"  # Super Mario Odyssey

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            emu_root = root / "eden" / "nand" / "user" / "save" / "0000000000000000"
            (emu_root / "00112233445566778899AABBCCDDEEFF").mkdir(parents=True)
            # Recomp instalado em disco extra (~/hd500/...) com save inicial recém-criado
            hd500 = root / "hd500"
            recomp_save_dir = hd500 / "Super Mario Odyssey" / "Super-Odyssey-Recomp" / "save"
            recomp_save_dir.mkdir(parents=True)
            (recomp_save_dir / "File1.bin").write_bytes(b"fresh-empty-save")
            (recomp_save_dir / "Common.bin").write_bytes(b"fresh-common")

            state_dir = root / "state"
            state_dir.mkdir()

            zips_dir = root / "remote"
            zips_dir.mkdir()
            odyssey_zip = zips_dir / "odyssey - 2026-12-15.zip"
            with zipfile.ZipFile(odyssey_zip, "w") as zf:
                zf.writestr(".nx_save_meta.bin", _make_nx_meta(title_id))
                zf.writestr("File1.bin", b"cloud-odyssey-progress")
                zf.writestr("Common.bin", b"cloud-odyssey-common")

            class FakeBackend:
                def list_folders(self):
                    return ["Super Mario Odyssey"]

                def list_zips(self, _folder):
                    return [SimpleNamespace(name=odyssey_zip.name, mod_time="2026-12-15T12:00:00Z")]

                def download_file(self, _folder, name, dest: Path):
                    dest.write_bytes((zips_dir / name).read_bytes())

            config = mod.SyncConfig(
                remote="memcard-jksv:",
                state_dir=state_dir,
                pc_prefix="PC - ",
                games=(),
                auto_discover_recomps=False,
                auto_scan_mounted_drives=True,
                recomp_scan_roots=(),
                game_profiles={"Super Mario Odyssey": "odyssey"},
                emulator_save_roots=(
                    mod.EmulatorSaveRoot(
                        name="Eden",
                        root_dir=emu_root,
                        process_names=("eden",),
                        create_missing=True,
                        enabled=True,
                    ),
                ),
            )
            # Simula cache negativo ativo de antes do primeiro save existir
            state: dict = {
                "unmatched_recomps": {
                    "Super Mario Odyssey": {
                        "reason": "no_match",
                        "checked_at": mod.time.time(),
                    }
                }
            }
            backend = FakeBackend()

            discovered_emu = mod.discover_emulator_games(config, backend, state)
            self.assertEqual(len(discovered_emu), 1)
            # Caminho sintético create_missing não existe no disco
            self.assertFalse(discovered_emu[0].local_dir.is_dir())
            existing_emu_folders = {
                g.jksv_folder for g in discovered_emu if g.local_dir.is_dir()
            }
            self.assertEqual(existing_emu_folders, set())

            discovered_recomps = mod.discover_recomp_games(
                config,
                backend,
                state,
                already_mapped_folders=existing_emu_folders,
                only_folders={"Super Mario Odyssey"},
                mounted_roots=(hd500,),
                force_rescan=True,
            )
            self.assertEqual(len(discovered_recomps), 1)
            self.assertEqual(discovered_recomps[0].local_dir, recomp_save_dir)

            res = mod.sync_game(
                discovered_recomps[0],
                config=config,
                backend=backend,
                state=state,
                mode="sync",
                force_pull=True,
            )
            self.assertEqual(res.action, "pulled")
            self.assertEqual(
                (recomp_save_dir / "File1.bin").read_bytes(),
                b"cloud-odyssey-progress",
            )
            self.assertEqual(
                (recomp_save_dir / "Common.bin").read_bytes(),
                b"cloud-odyssey-common",
            )

    def test_single_game_discovers_both_existing_eden_and_plain_home_hd500_recomp(self):
        mod = _load_switch_pc_sync()
        title_id = "0100000000010000"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_home = root / "home"
            emu_root = fake_home / ".local" / "share" / "eden" / "nand" / "user" / "save" / "0000000000000000"
            eden_game_dir = emu_root / "00112233445566778899AABBCCDDEEFF" / title_id
            eden_game_dir.mkdir(parents=True)

            hd500 = fake_home / "hd500"
            recomp_save_dir = hd500 / "Super Mario Odyssey" / "Super-Odyssey-Recomp" / "save"
            recomp_save_dir.mkdir(parents=True)
            (recomp_save_dir / "File1.bin").write_bytes(b"fresh")
            (recomp_save_dir / "Common.bin").write_bytes(b"fresh")

            state_dir = root / "state"
            state_dir.mkdir()
            zips_dir = root / "remote"
            zips_dir.mkdir()
            odyssey_zip = zips_dir / "Odyssey - 2026-12-20.zip"
            with zipfile.ZipFile(odyssey_zip, "w") as zf:
                zf.writestr(".nx_save_meta.bin", _make_nx_meta(title_id))
                zf.writestr("File1.bin", b"cloud-odyssey")
                zf.writestr("Common.bin", b"cloud-common")

            class FakeBackend:
                def __init__(self):
                    self.inspected_folders = []

                def list_folders(self):
                    return ["A Little to the Left", "Cuphead", "SUPER MARIO ODYSSEY"]

                def list_zips(self, folder):
                    self.inspected_folders.append(folder)
                    if folder == "SUPER MARIO ODYSSEY":
                        return [SimpleNamespace(name=odyssey_zip.name, mod_time="2026-12-20T12:00:00Z")]
                    return []

                def download_file(self, _folder, name, dest: Path):
                    dest.write_bytes((zips_dir / name).read_bytes())

            config = mod.SyncConfig(
                remote="memcard-jksv:",
                state_dir=state_dir,
                pc_prefix="PC - ",
                games=(),
                auto_discover_recomps=True,
                auto_scan_mounted_drives=True,
                recomp_scan_roots=(),
                game_profiles={"SUPER MARIO ODYSSEY": "Odyssey"},
                emulator_save_roots=(
                    mod.EmulatorSaveRoot(
                        name="Eden",
                        root_dir=emu_root,
                        process_names=("eden",),
                        create_missing=True,
                        enabled=True,
                    ),
                ),
            )
            backend = FakeBackend()
            state: dict = {}

            # 1. only_folders impede listar/logar jogos sem relação
            discovered_emu = mod.discover_emulator_games(
                config, backend, state, only_folders={"SUPER MARIO ODYSSEY"}
            )
            self.assertEqual(len(discovered_emu), 1)
            self.assertEqual(discovered_emu[0].local_dir, eden_game_dir)
            self.assertEqual(set(backend.inspected_folders), {"SUPER MARIO ODYSSEY"})

            # 2. resolve_recomp_scan_roots inclui ~/hd500 mesmo sem estar em /proc/mounts
            roots, extras = mod.resolve_recomp_scan_roots(
                config, mounted_roots=(), home_dir=fake_home
            )
            self.assertIn(hd500, roots)
            self.assertIn(hd500, extras)

            # 3. discover_recomp_games encontra o recomp mesmo com Eden já tendo a pasta no disco
            discovered_recomps = mod.discover_recomp_games(
                config,
                backend,
                state,
                already_mapped_folders=None,
                only_folders={"SUPER MARIO ODYSSEY"},
                mounted_roots=(hd500,),
                force_rescan=True,
            )
            self.assertEqual(len(discovered_recomps), 1)
            self.assertEqual(discovered_recomps[0].local_dir, recomp_save_dir)

    def test_odyssey_recomp_save_0_resolves_leaf_slot_and_ext_fallback(self):
        mod = _load_switch_pc_sync()
        title_id = "0100000000010000"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_home = root / "home"
            recomp_root = fake_home / "Odyssey" / "Super-Odyssey-Recomp"
            save_0 = recomp_root / "save" / "save_0"
            save_1 = recomp_root / "save" / "save_1"
            save_0.mkdir(parents=True)
            save_1.mkdir(parents=True)
            # Nomes distintos dos arquivos do zip (fallback por extensão .bin + afinidade recomp)
            (save_0 / "slot0.bin").write_bytes(b"new-slot0")
            (save_1 / "slot1.bin").write_bytes(b"old-slot1")
            import os
            now = mod.time.time()
            os.utime(save_1 / "slot1.bin", (now - 100, now - 100))
            os.utime(save_0 / "slot0.bin", (now, now))

            state_dir = root / "state"
            state_dir.mkdir()
            zips_dir = root / "remote"
            zips_dir.mkdir()
            odyssey_zip = zips_dir / "Odyssey - 2026-12-20.zip"
            with zipfile.ZipFile(odyssey_zip, "w") as zf:
                zf.writestr(".nx_save_meta.bin", _make_nx_meta(title_id))
                zf.writestr("File1.bin", b"cloud-odyssey")
                zf.writestr("Common.bin", b"cloud-common")

            class FakeBackend:
                def list_folders(self):
                    return ["SUPER MARIO ODYSSEY"]

                def list_zips(self, _folder):
                    return [SimpleNamespace(name=odyssey_zip.name, mod_time="2026-12-20T12:00:00Z")]

                def download_file(self, _folder, name, dest: Path):
                    dest.write_bytes((zips_dir / name).read_bytes())

            config = mod.SyncConfig(
                remote="memcard-jksv:",
                state_dir=state_dir,
                pc_prefix="PC - ",
                games=(),
                auto_discover_recomps=True,
                auto_scan_mounted_drives=True,
                recomp_scan_roots=(),
                game_profiles={"SUPER MARIO ODYSSEY": "Odyssey"},
            )

            # 1. ~/Odyssey/Super-Odyssey-Recomp descoberto mesmo sem prefixo hd*/games*
            roots, extras = mod.resolve_recomp_scan_roots(
                config, mounted_roots=(), home_dir=fake_home
            )
            self.assertIn(recomp_root, roots)
            self.assertIn(recomp_root, extras)

            # 2. Com nomes diferentes (fallback por extensão .bin) e irmãos save_0 / save_1,
            #    escolhe exatamente o slot folha mais recente: save/save_0
            discovered = mod.discover_recomp_games(
                config,
                FakeBackend(),
                {},
                only_folders={"SUPER MARIO ODYSSEY"},
                mounted_roots=(recomp_root,),
                force_rescan=True,
            )
            self.assertEqual(len(discovered), 1)
            self.assertEqual(discovered[0].local_dir, save_0)

            # 3. Também escolhe save/save_0 quando há match exato de arquivos em save/save_0 e save/save_1
            (save_0 / "File1.bin").write_bytes(b"a")
            (save_0 / "Common.bin").write_bytes(b"b")
            (save_1 / "File1.bin").write_bytes(b"c")
            (save_1 / "Common.bin").write_bytes(b"d")
            os.utime(save_0 / "File1.bin", (now + 10, now + 10))
            discovered_exact = mod.discover_recomp_games(
                config,
                FakeBackend(),
                {},
                only_folders={"SUPER MARIO ODYSSEY"},
                mounted_roots=(recomp_root,),
                force_rescan=True,
            )
            self.assertEqual(len(discovered_exact), 1)
            self.assertEqual(discovered_exact[0].local_dir, save_0)

    def test_recomp_ignores_extracted_backup_dump_and_heals_stale_cache(self):
        mod = _load_switch_pc_sync()
        title_id = "0100000000010000"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hd500 = root / "hd500"
            game_parent = hd500 / "Super Mario Odyssey"

            # 1. Backup extraído do JKSV com data/hash + .nx_save_meta.bin (100% overlap)
            backup_dump = game_parent / "Odyssey - 2026-12-13_00-46-47_75ba85af99c8"
            backup_dump.mkdir(parents=True)
            (backup_dump / ".nx_save_meta.bin").write_bytes(_make_nx_meta(title_id))
            (backup_dump / "File1.bin").write_bytes(b"dump-file1")
            (backup_dump / "File2.bin").write_bytes(b"dump-file2")
            (backup_dump / "Common.bin").write_bytes(b"dump-common")

            # 2. Backup extraído renomeado (sem data no nome, mas com .nx_save_meta.bin)
            renamed_dump = game_parent / "extracted_renamed"
            renamed_dump.mkdir(parents=True)
            (renamed_dump / ".nx_save_meta.bin").write_bytes(_make_nx_meta(title_id))
            (renamed_dump / "File1.bin").write_bytes(b"renamed-file1")
            (renamed_dump / "File2.bin").write_bytes(b"renamed-file2")
            (renamed_dump / "Common.bin").write_bytes(b"renamed-common")

            # 3. Cópia solta sem .nx_save_meta.bin, sem data e sem marcadores de instalação
            loose_copy = game_parent / "loose_copy"
            loose_copy.mkdir(parents=True)
            (loose_copy / "File1.bin").write_bytes(b"loose-file1")
            (loose_copy / "Common.bin").write_bytes(b"loose-common")

            # 4. Instalação real do recomp com settings.ini e pasta save/save_0
            recomp_root = game_parent / "Super-Odyssey-Recomp"
            save_0 = recomp_root / "save" / "save_0"
            save_0.mkdir(parents=True)
            (recomp_root / "settings.ini").write_text("[General]\n", encoding="utf-8")
            (save_0 / "File1.bin").write_bytes(b"local-recomp-file1")
            (save_0 / "Common.bin").write_bytes(b"local-recomp-common")

            state_dir = root / "state"
            state_dir.mkdir()
            zips_dir = root / "remote"
            zips_dir.mkdir()
            odyssey_zip = zips_dir / "Odyssey - 2026-12-20_10-00-00.zip"
            with zipfile.ZipFile(odyssey_zip, "w") as zf:
                zf.writestr(".nx_save_meta.bin", _make_nx_meta(title_id))
                zf.writestr("File1.bin", b"cloud-odyssey-file1")
                zf.writestr("File2.bin", b"cloud-odyssey-file2")
                zf.writestr("Common.bin", b"cloud-odyssey-common")

            class FakeBackend:
                def list_folders(self):
                    return ["SUPER MARIO ODYSSEY"]

                def list_zips(self, _folder):
                    return [SimpleNamespace(name=odyssey_zip.name, mod_time="2026-12-20T13:00:00Z")]

                def download_file(self, _folder, name, dest: Path):
                    dest.write_bytes((zips_dir / name).read_bytes())

            config = mod.SyncConfig(
                remote="memcard-jksv:",
                state_dir=state_dir,
                pc_prefix="PC - ",
                games=(),
                auto_discover_recomps=True,
                auto_scan_mounted_drives=True,
                recomp_scan_roots=(),
                game_profiles={"SUPER MARIO ODYSSEY": "Odyssey"},
            )
            state: dict = {
                "discovered_recomps": {
                    "SUPER MARIO ODYSSEY": {
                        "local_dir": str(backup_dump),
                        "process_names": ["Odyssey"],
                    }
                }
            }

            # _load_cached_games_offline deve ignorar cache apontando para dump de backup
            offline = mod._load_cached_games_offline(config, state)
            self.assertEqual(offline, [])

            # Mesmo com force_rescan=False, o cache stale é invalidado e corrigido para save/save_0
            backend = FakeBackend()
            discovered = mod.discover_recomp_games(
                config,
                backend,
                state,
                only_folders={"SUPER MARIO ODYSSEY"},
                mounted_roots=(hd500,),
                force_rescan=False,
            )
            self.assertEqual(len(discovered), 1)
            self.assertEqual(discovered[0].local_dir, save_0)
            self.assertEqual(
                state["discovered_recomps"]["SUPER MARIO ODYSSEY"]["local_dir"],
                str(save_0),
            )

            # force_pull grava em save/save_0 e NÃO toca no backup_dump antigo
            res = mod.sync_game(
                discovered[0],
                config=config,
                backend=backend,
                state=state,
                mode="sync",
                force_pull=True,
            )
            self.assertEqual(res.action, "pulled")
            self.assertEqual((save_0 / "File1.bin").read_bytes(), b"cloud-odyssey-file1")
            self.assertEqual((backup_dump / "File1.bin").read_bytes(), b"dump-file1")
