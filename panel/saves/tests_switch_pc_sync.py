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

            # 1. ~/Odyssey/Super-Odyssey-Recomp descoberto (pela pasta pai ~/Odyssey) mesmo sem prefixo hd*/games*
            roots, extras = mod.resolve_recomp_scan_roots(
                config, mounted_roots=(), home_dir=fake_home
            )
            self.assertTrue(
                any(r == recomp_root or r in recomp_root.parents for r in roots)
            )
            self.assertTrue(
                any(r == recomp_root or r in recomp_root.parents for r in extras)
            )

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


def _encode_binary_vdf_shortcuts(entries: list[dict]) -> bytes:
    buf = bytearray()
    buf.append(0)
    buf.extend(b"shortcuts\x00")
    for idx, entry in enumerate(entries):
        buf.append(0)
        buf.extend(f"{idx}\x00".encode("utf-8"))
        for key, val in entry.items():
            if isinstance(val, int):
                buf.append(2)
                buf.extend(f"{key}\x00".encode("utf-8"))
                buf.extend(struct.pack("<i", val))
            else:
                buf.append(1)
                buf.extend(f"{key}\x00".encode("utf-8"))
                buf.extend(f"{val}\x00".encode("utf-8"))
        buf.append(8)
    buf.append(8)
    buf.append(8)
    return bytes(buf)


class SwitchPcSyncUniversalRecompTests(SimpleTestCase):
    def test_universal_discovery_all_five_recomps_and_config_or_shortcut_roots(self):
        mod = _load_switch_pc_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_home = root / "home"
            custom_disk = root / "other-disk"
            desktop_dir = fake_home / ".local" / "share" / "applications"
            desktop_dir.mkdir(parents=True)
            steam_root = fake_home / ".local" / "share" / "Steam"
            steam_cfg = steam_root / "userdata" / "12345" / "config"
            steam_cfg.mkdir(parents=True)

            # 1. Super-Odyssey-Recomp em disco custom apontado via ~/.config/super-odyssey-pc-recomp/data-folder.txt
            ody_root = custom_disk / "Super-Odyssey-Recomp"
            ody_save = ody_root / "save" / "save_0"
            ody_save.mkdir(parents=True)
            (ody_root / "settings.ini").write_text("[General]\n", encoding="utf-8")
            (ody_save / "File1.bin").write_bytes(b"ody1")
            (ody_save / "Common.bin").write_bytes(b"odyc")
            ody_cfg = fake_home / ".config" / "super-odyssey-pc-recomp"
            ody_cfg.mkdir(parents=True)
            (ody_cfg / "data-folder.txt").write_text(f"{ody_root}\n", encoding="utf-8")

            # 2. LAS Recomp em ~/.local/share/lasrecomp (alias -> Link's Awakening)
            las_root = fake_home / ".local" / "share" / "lasrecomp"
            las_save = las_root / "save"
            las_save.mkdir(parents=True)
            (las_root / "larecomp.ini").write_text("[main]\n", encoding="utf-8")
            (las_save / "slot1.sav").write_bytes(b"las1")

            # 3. SuperWonders em ~/hd500/SuperWonders/save (alias -> Super Mario Bros. Wonder, sem palavra "recomp")
            sw_root = fake_home / "hd500" / "SuperWonders"
            sw_save = sw_root / "save"
            sw_save.mkdir(parents=True)
            (sw_root / "SuperWonders.AppImage").write_bytes(b"app")
            (sw_save / "game_data.sav").write_bytes(b"wonder1")

            # 4. Metroid Dread Recomp em ~/.local/share/MetroidDreadRecomp/Metroid Dread_data/save
            md_root = fake_home / ".local" / "share" / "MetroidDreadRecomp"
            md_save = md_root / "Metroid Dread_data" / "save"
            md_save.mkdir(parents=True)
            (md_save / "profile0.bmssv").write_bytes(b"md1")

            # 5. TOTK Recomp apontado via totk.ini (profile_dir=...) em outro disco
            totk_root = custom_disk / "TOTK"
            totk_prof = totk_root / "profile"
            totk_prof.mkdir(parents=True)
            (totk_prof / "progress.sav").write_bytes(b"totk1")
            totk_cfg = fake_home / ".config" / "totk-recomp"
            totk_cfg.mkdir(parents=True)
            (totk_cfg / "totk.ini").write_text(f"profile_dir={totk_prof}\n", encoding="utf-8")

            # Atalho .desktop apontando para SuperWonders e atalho Steam apontando para TOTK
            (desktop_dir / "LAS Recomp.desktop").write_text(
                f"[Desktop Entry]\nName=LAS Recomp\nExec={las_root}/LAS.AppImage\n",
                encoding="utf-8",
            )
            (desktop_dir / "TOTK.desktop").write_text(
                f"[Desktop Entry]\nName=TOTK\nExec={totk_root}/TOTK.AppImage\n",
                encoding="utf-8",
            )
            (steam_cfg / "shortcuts.vdf").write_bytes(
                _encode_binary_vdf_shortcuts(
                    [
                        {
                            "appid": 123456789,
                            "appname": "SuperWonders",
                            "exe": f'"{sw_root}/SuperWonders.AppImage"',
                            "StartDir": f'"{sw_root}"',
                            "LaunchOptions": "",
                        }
                    ]
                )
            )

            state_dir = root / "state"
            state_dir.mkdir()
            remote_dir = root / "remote"
            remote_dir.mkdir()
            game_specs = {
                "SUPER MARIO ODYSSEY": ("File1.bin", "Common.bin"),
                "The Legend of Zelda Link's Awakening": ("slot1.sav",),
                "Super Mario Bros. Wonder": ("game_data.sav",),
                "Metroid Dread": ("profile0.bmssv",),
                "The Legend of Zelda Tears of the Kingdom": ("progress.sav",),
            }
            for folder, files in game_specs.items():
                zpath = remote_dir / f"{folder}.zip"
                with zipfile.ZipFile(zpath, "w") as zf:
                    for fn in files:
                        zf.writestr(fn, b"cloud-" + fn.encode("utf-8"))

            class FakeBackend:
                def list_folders(self):
                    return list(game_specs.keys())

                def list_zips(self, folder):
                    return [SimpleNamespace(name=f"{folder}.zip", mod_time="2026-12-20T12:00:00Z")]

                def download_file(self, folder, _name, dest: Path):
                    dest.write_bytes((remote_dir / f"{folder}.zip").read_bytes())

            config = mod.SyncConfig(
                remote="memcard-jksv:",
                state_dir=state_dir,
                pc_prefix="PC - ",
                games=(),
                auto_discover_recomps=True,
                auto_scan_mounted_drives=True,
                recomp_scan_roots=(fake_home / ".local" / "share",),
            )

            # resolve_recomp_scan_roots encontra data-folder.txt, totk.ini, shortcuts.vdf e ~/hd500
            roots, _extras = mod.resolve_recomp_scan_roots(
                config,
                mounted_roots=(),
                home_dir=fake_home,
                desktop_dirs=(desktop_dir,),
                steam_roots=(steam_root,),
            )
            roots_resolved = {p.resolve() for p in roots}
            self.assertIn(ody_root.resolve(), roots_resolved)
            self.assertIn(totk_prof.resolve(), roots_resolved)
            self.assertIn(sw_root.resolve(), roots_resolved)

            # discover_recomp_games encontra todos os 5 recomps com suas pastas exatas
            discovered = mod.discover_recomp_games(
                config,
                FakeBackend(),
                {},
                mounted_roots=(fake_home / ".local" / "share", fake_home / "hd500", custom_disk),
                desktop_dirs=(desktop_dir,),
                force_rescan=True,
            )
            found_map = {g.jksv_folder: g.local_dir for g in discovered}
            self.assertEqual(found_map["SUPER MARIO ODYSSEY"], ody_save)
            self.assertEqual(found_map["The Legend of Zelda Link's Awakening"], las_save)
            self.assertEqual(found_map["Super Mario Bros. Wonder"], sw_save)
            self.assertEqual(found_map["Metroid Dread"], md_save)
            self.assertEqual(found_map["The Legend of Zelda Tears of the Kingdom"], totk_prof)

            # find_matching_desktop_entry casa LAS Recomp.desktop e TOTK.desktop via alias
            las_desk = mod.find_matching_desktop_entry(
                "The Legend of Zelda Link's Awakening", las_save, desktop_dirs=(desktop_dir,)
            )
            totk_desk = mod.find_matching_desktop_entry(
                "The Legend of Zelda Tears of the Kingdom", totk_prof, desktop_dirs=(desktop_dir,)
            )
            self.assertIsNotNone(las_desk)
            self.assertEqual(las_desk[0].name, "LAS Recomp.desktop")
            self.assertIsNotNone(totk_desk)
            self.assertEqual(totk_desk[0].name, "TOTK.desktop")

            # --wrap-auto target resolver identifica o jogo pelo caminho do executável
            resolved_sw = mod._resolve_wrap_target_from_command(
                [str(sw_root / "SuperWonders.AppImage")], discovered
            )
            self.assertEqual([g.jksv_folder for g in resolved_sw], ["Super Mario Bros. Wonder"])
            resolved_none = mod._resolve_wrap_target_from_command(
                ["/opt/unknown/SomeOtherGame.AppImage"], discovered
            )
            self.assertEqual(resolved_none, [])

    def test_steam_wrappers_install_idempotent_skip_srm_and_unwrap(self):
        mod = _load_switch_pc_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            steam_root = root / "Steam"
            cfg_dir = steam_root / "userdata" / "999" / "config"
            cfg_dir.mkdir(parents=True)

            ody_root = root / "hd500" / "Super-Odyssey-Recomp"
            ody_save = ody_root / "save" / "save_0"
            ody_save.mkdir(parents=True)
            totk_root = root / "hd500" / "TOTK"
            totk_prof = totk_root / "profile"
            totk_prof.mkdir(parents=True)

            # Atalho 1: manual (deve ser envolvido em localconfig.vdf)
            # Atalho 2: criado pelo SRM Recomp parser com --wrap-auto (deve ser pulado)
            shortcuts_bytes = _encode_binary_vdf_shortcuts(
                [
                    {
                        "appid": 2001,
                        "appname": "Super Mario Odyssey",
                        "exe": f'"{ody_root}/Odyssey.AppImage"',
                        "StartDir": f'"{ody_root}"',
                        "LaunchOptions": "",
                    },
                    {
                        "appid": 2002,
                        "appname": "TOTK",
                        "exe": '"/home/u/.local/bin/memcard-switch-sync"',
                        "StartDir": f'"{totk_root}"',
                        "LaunchOptions": f'--wrap-auto -- "{totk_root}/TOTK.AppImage"',
                    },
                ]
            )
            (cfg_dir / "shortcuts.vdf").write_bytes(shortcuts_bytes)

            localconfig = cfg_dir / "localconfig.vdf"
            localconfig.write_text(
                '"UserLocalConfigStore"\n{\n\t"Software"\n\t{\n\t\t"Valve"\n\t\t{\n\t\t\t"Steam"\n\t\t\t{\n\t\t\t\t"apps"\n\t\t\t\t{\n\t\t\t\t\t"2001"\n\t\t\t\t\t{\n\t\t\t\t\t\t"LastPlayed"\t\t"0"\n\t\t\t\t\t}\n\t\t\t\t\t"2002"\n\t\t\t\t\t{\n\t\t\t\t\t\t"LastPlayed"\t\t"0"\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n',
                encoding="utf-8",
            )

            games = [
                mod.GameMapping("SUPER MARIO ODYSSEY", "SUPER MARIO ODYSSEY", ody_save),
                mod.GameMapping(
                    "The Legend of Zelda Tears of the Kingdom",
                    "The Legend of Zelda Tears of the Kingdom",
                    totk_prof,
                ),
            ]
            orig_running = mod._is_steam_running
            mod._is_steam_running = lambda: False
            try:
                fake_bin = root / "memcard-switch-sync"
                reports, warnings = mod.install_steam_wrappers(
                    games, steam_roots=(steam_root,), sync_bin=fake_bin, dry_run=False
                )
                self.assertEqual(warnings, [])
                self.assertEqual(len(reports), 2)
                self.assertTrue(any("SRM --wrap-auto já ativo" in r for r in reports))
                self.assertTrue(localconfig.with_name("localconfig.vdf.memcard.bak").is_file())
                updated_text = localconfig.read_text(encoding="utf-8")
                self.assertIn("memcard-switch-sync", updated_text)
                self.assertIn("--wrap -- %command%", updated_text)

                # Idempotente: segunda chamada não duplica wrapper
                reports_2, warnings_2 = mod.install_steam_wrappers(
                    games, steam_roots=(steam_root,), sync_bin=fake_bin, dry_run=False
                )
                self.assertEqual(warnings_2, [])
                self.assertFalse(any("Steam wrapper ativado" in r for r in reports_2))

                # Unwrap remove wrapper limpo
                un_reports, un_warnings = mod.unwrap_steam_wrappers(
                    steam_roots=(steam_root,), dry_run=False
                )
                self.assertEqual(un_warnings, [])
                self.assertEqual(len(un_reports), 1)
                self.assertNotIn("memcard-switch-sync", localconfig.read_text(encoding="utf-8"))
            finally:
                mod._is_steam_running = orig_running

    def test_merge_discovered_games_keeps_recomp_and_drops_synthetic_emu(self):
        mod = _load_switch_pc_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real_emu_dir = root / "eden" / "0100000000010000"
            real_emu_dir.mkdir(parents=True)
            synthetic_emu_dir = root / "eden" / "0100152000022000"  # não existe
            recomp_dir = root / "hd500" / "Odyssey" / "save_0"
            recomp_dir.mkdir(parents=True)
            mk_recomp_dir = root / "hd500" / "MK8" / "save"
            mk_recomp_dir.mkdir(parents=True)

            merged = mod._merge_discovered_games(
                [],
                [
                    mod.GameMapping("SUPER MARIO ODYSSEY", "SUPER MARIO ODYSSEY", real_emu_dir),
                    mod.GameMapping("Mario Kart 8 Deluxe", "Mario Kart 8 Deluxe", synthetic_emu_dir),
                ],
                [
                    mod.GameMapping("SUPER MARIO ODYSSEY", "SUPER MARIO ODYSSEY", recomp_dir),
                    mod.GameMapping("Mario Kart 8 Deluxe", "Mario Kart 8 Deluxe", mk_recomp_dir),
                ],
            )
            names_and_dirs = {(g.name, g.local_dir) for g in merged}
            self.assertIn(("SUPER MARIO ODYSSEY", real_emu_dir), names_and_dirs)
            self.assertIn(("SUPER MARIO ODYSSEY (Recomp)", recomp_dir), names_and_dirs)
            self.assertIn(("Mario Kart 8 Deluxe", mk_recomp_dir), names_and_dirs)
            self.assertNotIn(("Mario Kart 8 Deluxe", synthetic_emu_dir), names_and_dirs)

    def test_discover_recomp_games_skips_remote_downloads_for_uninstalled_games_and_uses_signature_cache(self):
        mod = _load_switch_pc_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hd500 = root / "hd500"
            ody_save = hd500 / "Super-Odyssey-Recomp" / "save" / "save_0"
            ody_save.mkdir(parents=True)
            (hd500 / "Super-Odyssey-Recomp" / "settings.ini").write_text("[General]\n", encoding="utf-8")
            (ody_save / "File1.bin").write_bytes(b"local1")
            (ody_save / "Common.bin").write_bytes(b"localc")

            state_dir = root / "state"
            state_dir.mkdir()
            remote_dir = root / "remote"
            remote_dir.mkdir()
            ody_zip = remote_dir / "Odyssey - 2026-12-20.zip"
            with zipfile.ZipFile(ody_zip, "w") as zf:
                zf.writestr("File1.bin", b"cloud1")
                zf.writestr("Common.bin", b"cloudc")

            all_folders = [f"Unrelated Game {i}" for i in range(49)] + ["SUPER MARIO ODYSSEY"]

            class CountingBackend:
                def __init__(self):
                    self.list_zips_calls = []
                    self.download_calls = []

                def list_folders(self):
                    return all_folders

                def list_zips(self, folder):
                    self.list_zips_calls.append(folder)
                    if folder == "SUPER MARIO ODYSSEY":
                        return [SimpleNamespace(name=ody_zip.name, mod_time="2026-12-20T12:00:00Z")]
                    return [SimpleNamespace(name="dummy.zip", mod_time="2026-12-20T12:00:00Z")]

                def download_file(self, folder, name, dest: Path):
                    self.download_calls.append((folder, name))
                    dest.write_bytes(ody_zip.read_bytes())

            config = mod.SyncConfig(
                remote="memcard-jksv:",
                state_dir=state_dir,
                pc_prefix="PC - ",
                games=(),
                auto_discover_recomps=True,
                auto_scan_mounted_drives=True,
                recomp_scan_roots=(),
            )
            state: dict = {}
            backend = CountingBackend()

            # 1ª passada: entre 50 jogos remotos, baixa APENAS o único jogo com pasta local compatível
            found_1 = mod.discover_recomp_games(
                config,
                backend,
                state,
                mounted_roots=(hd500,),
                force_rescan=True,
            )
            self.assertEqual(len(found_1), 1)
            self.assertEqual(found_1[0].local_dir, ody_save)
            self.assertEqual(backend.download_calls, [("SUPER MARIO ODYSSEY", ody_zip.name)])
            self.assertEqual(backend.list_zips_calls, ["SUPER MARIO ODYSSEY"])

            # 2ª passada com force_rescan=True: reutiliza state["remote_signatures"] (0 downloads!)
            backend.download_calls.clear()
            found_2 = mod.discover_recomp_games(
                config,
                backend,
                state,
                mounted_roots=(hd500,),
                force_rescan=True,
            )
            self.assertEqual(len(found_2), 1)
            self.assertEqual(found_2[0].local_dir, ody_save)
            self.assertEqual(backend.download_calls, [])

    def test_future_tombstone_preserves_local_and_prevents_reupload(self):
        import json

        mod = _load_switch_pc_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            local_dir = root / "recomp-save"
            local_dir.mkdir(parents=True)
            save_file = local_dir / "File1.bin"
            save_file.write_bytes(b"switch-local-save")
            state_dir = root / "state"
            meta_dir = state_dir / "meta" / "celeste"
            meta_dir.mkdir(parents=True)
            (meta_dir / ".nx_save_meta.bin").write_bytes(b"meta")

            tombstone = {
                "scope": "game",
                "game": "Celeste",
                "slug": "celeste",
                "deleted_at": "2099-01-01T00:00:00+00:00",
                "deleted_hashes": [],
                "deleted_files": ["Celeste.zip"],
            }

            class _TombstoneBackend:
                def __init__(self):
                    self.uploaded = []

                def list_folders(self):
                    return []

                def list_zips(self, _folder):
                    return []

                def upload_file(self, *args):
                    self.uploaded.append(args)

                def download_root_file(self, rel_name: str, dest: Path) -> bool:
                    if rel_name == ".memcard-deleted/celeste.json":
                        dest.write_text(json.dumps(tombstone), encoding="utf-8")
                        return True
                    return False

            backend = _TombstoneBackend()
            config = mod.SyncConfig(
                remote="memcard-jksv:",
                state_dir=state_dir,
                pc_prefix="PC - ",
                games=(),
            )
            game = mod.GameMapping("Celeste", "Celeste", local_dir)
            state: dict = {"games": {"celeste": {"last_synced_hash": "old", "last_remote_zip": "Celeste.zip"}}}

            res = mod.sync_game(
                game,
                config=config,
                backend=backend,
                state=state,
                mode="sync",
                ignore_running=True,
            )
            self.assertEqual(res.action, "conflict")
            self.assertEqual(save_file.read_bytes(), b"switch-local-save")
            self.assertEqual((meta_dir / ".nx_save_meta.bin").read_bytes(), b"meta")
            self.assertEqual(backend.uploaded, [])
            self.assertEqual(state["games"]["celeste"]["last_synced_hash"], "old")
            self.assertNotIn("last_deleted_at", state["games"]["celeste"])
            retry = mod.sync_game(game, config=config, backend=backend, state=state, mode="sync", ignore_running=True)
            self.assertEqual(retry.action, "conflict")
            self.assertEqual(backend.uploaded, [])
