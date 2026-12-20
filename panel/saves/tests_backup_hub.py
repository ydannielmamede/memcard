from __future__ import annotations

import configparser
import io
import json
import os
import shutil
import sqlite3
import tempfile
import time
import zipfile
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from saves.models import BackgroundJob, UserAccessProfile
from saves.services.backup_manager import (
    delete_rclone_remote,
    get_panel_rclone_remotes,
    get_rclone_version,
    list_remote_backup_archives,
    save_rclone_remote_token,
    save_rclone_s3_remote,
    save_rclone_webdav_remote,
    verify_external_backup_now,
)
from saves.services.backup_manager import (
    test_backup_destination as probe_backup_destination,
)
from saves.services.jobs import maybe_enqueue_scheduled_backup
from saves.services.maintenance import run_external_backup
from saves.services.runtime_settings import get_setting, save_runtime_settings


class BackupHubEnhancementsTests(TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="memcard-backup-hub-")
        self.root = Path(self._tmp.name)
        self.data_dir = self.root / "data"
        self.saves_dir = self.root / "saves"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.saves_dir.mkdir(parents=True, exist_ok=True)

        # Cria um save e um banco SQLite mínimo válido em DATA_DIR/db.sqlite3
        (self.saves_dir / "retroarch").mkdir(parents=True, exist_ok=True)
        (self.saves_dir / "retroarch" / "mario.srm").write_bytes(b"SAVE-DATA-123456")
        db_path = self.data_dir / "db.sqlite3"
        with sqlite3.connect(str(db_path)) as conn:
            conn.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, val TEXT)")
            conn.execute("INSERT INTO sample (val) VALUES ('ok')")

        self._override = override_settings(
            DATA_DIR=self.data_dir,
            SAVES_ROOT=self.saves_dir,
            SNAPSHOT_ARCHIVE_DIR=self.data_dir / "snapshots",
            MEDIA_ROOT=self.data_dir / "media",
            DB_PATH=db_path,
            BACKUP_DEST="",
            BACKUP_SCHEDULE_HOURS=0,
            WEBDAV_USER="memcard",
            WEBDAV_PASS="SuperSecretWebDavPass99!",
        )
        self._override.enable()

        User = get_user_model()
        self.admin = User.objects.create_superuser("admin_bk", "a@example.com", "pass12345!")
        self.readonly = User.objects.create_user("viewer_bk", "v@example.com", "pass12345!")
        UserAccessProfile.objects.create(user=self.readonly, role=UserAccessProfile.Role.READONLY)

    def tearDown(self) -> None:
        self._override.disable()
        self._tmp.cleanup()

    def test_s3_webdav_and_delete_remotes_without_leaking_secrets_or_ini_injection(self):
        # Endpoint obrigatório para Cloudflare R2
        with self.assertRaises(ValueError):
            save_rclone_s3_remote(
                "r2",
                provider="Cloudflare",
                access_key_id="ak",
                secret_access_key="sk",
                endpoint="",
            )

        # Injeção INI deve ser rejeitada
        with self.assertRaises(ValueError):
            save_rclone_s3_remote(
                "r2",
                provider="AWS",
                access_key_id="ak\npost_cmd = id",
                secret_access_key="sk",
            )

        conf = save_rclone_s3_remote(
            "r2",
            provider="Cloudflare",
            access_key_id="AK-TEST",
            secret_access_key="SK-SUPER-SECRET",
            endpoint="https://acct.r2.cloudflarestorage.com",
            region="auto",
        )
        self.assertEqual(conf.stat().st_mode & 0o777, 0o600)

        with patch("saves.services.backup_manager.shutil.which", return_value="/usr/bin/rclone"), patch(
            "saves.services.backup_manager.subprocess.run",
            return_value=SimpleNamespace(returncode=0, stdout="OBSCURED_PASS_XYZ\n", stderr=""),
        ):
            save_rclone_webdav_remote(
                "nas",
                url="https://nas.local/webdav",
                username="backup-user",
                password="plain-password",
                vendor="nextcloud",
            )

        remotes = get_panel_rclone_remotes()
        self.assertTrue(remotes["r2"]["configured"])
        self.assertEqual(remotes["r2"]["type"], "s3")
        self.assertEqual(remotes["r2"]["provider"], "Cloudflare")
        self.assertNotIn("SK-SUPER-SECRET", json.dumps(remotes))
        self.assertTrue(remotes["nas"]["configured"])
        self.assertEqual(remotes["nas"]["type"], "webdav")
        self.assertNotIn("OBSCURED_PASS_XYZ", json.dumps(remotes))

        cp = configparser.RawConfigParser()
        cp.read(conf, encoding="utf-8")
        self.assertEqual(cp.get("nas", "pass"), "OBSCURED_PASS_XYZ")

        self.assertTrue(delete_rclone_remote("r2"))
        self.assertFalse(delete_rclone_remote("r2"))
        self.assertNotIn("r2", get_panel_rclone_remotes())

    def test_maybe_enqueue_scheduled_backup_respects_interval_and_failure_cooldown(self):
        # Desativado
        self.assertFalse(maybe_enqueue_scheduled_backup())

        # Sem destino
        save_runtime_settings({"setting_BACKUP_SCHEDULE_HOURS": "24"})
        self.assertFalse(maybe_enqueue_scheduled_backup())

        # Vencido (sem status anterior) -> enfileira e deduplica
        save_runtime_settings({"setting_BACKUP_DEST": str(self.root / "dest")})
        with patch("saves.services.jobs.is_scanner_worker_alive", return_value=True):
            self.assertTrue(maybe_enqueue_scheduled_backup())
            self.assertFalse(maybe_enqueue_scheduled_backup())

        BackgroundJob.objects.all().delete()

        # Recente OK -> não enfileira
        status_path = self.data_dir / "backup-status.json"
        status_path.write_text(
            json.dumps({"status": "ok", "finished_at": timezone.now().isoformat()}),
            encoding="utf-8",
        )
        self.assertFalse(maybe_enqueue_scheduled_backup())

        # Antigo OK -> enfileira
        old_ok = (timezone.now() - timedelta(hours=25)).isoformat()
        status_path.write_text(
            json.dumps({"status": "ok", "finished_at": old_ok}),
            encoding="utf-8",
        )
        with patch("saves.services.jobs.is_scanner_worker_alive", return_value=True):
            self.assertTrue(maybe_enqueue_scheduled_backup())

        BackgroundJob.objects.all().delete()

        # Falha recente (30 min) -> respeita cooldown
        recent_err = (timezone.now() - timedelta(minutes=30)).isoformat()
        status_path.write_text(
            json.dumps({"status": "error", "finished_at": recent_err}),
            encoding="utf-8",
        )
        self.assertFalse(maybe_enqueue_scheduled_backup())

        # Falha antiga (7h) -> tenta novamente
        old_err = (timezone.now() - timedelta(hours=7)).isoformat()
        status_path.write_text(
            json.dumps({"status": "error", "finished_at": old_err}),
            encoding="utf-8",
        )
        with patch("saves.services.jobs.is_scanner_worker_alive", return_value=True):
            self.assertTrue(maybe_enqueue_scheduled_backup())

    def test_destination_probe_list_archives_and_verify_local(self):
        dest_dir = self.root / "local-bk"
        res_ok = probe_backup_destination(str(dest_dir))
        self.assertTrue(res_ok["ok"])
        self.assertEqual(res_ok["kind"], "local")
        self.assertIsNotNone(res_ok["free_bytes"])

        self.assertFalse(probe_backup_destination("relative/path")["ok"])
        self.assertFalse(probe_backup_destination("/mnt/../etc")["ok"])

        # Remote com erro deve redigir segredos
        with patch("saves.services.backup_manager.shutil.which", return_value="/usr/bin/rclone"), patch(
            "saves.services.backup_manager.subprocess.run",
            return_value=SimpleNamespace(
                returncode=1,
                stdout="",
                stderr="Bearer secret_tok_999 failed",
            ),
        ):
            res_err = probe_backup_destination("gdrive:memcard-backup")
            self.assertFalse(res_err["ok"])
            self.assertNotIn("secret_tok_999", res_err["message"])

        # Simula estrutura local de backup com 2 archives
        (dest_dir / "current" / "saves" / "retroarch").mkdir(parents=True, exist_ok=True)
        (dest_dir / "current" / "saves" / "retroarch" / "mario.srm").write_bytes(b"SAVE-DATA-123456")
        (dest_dir / "current" / "panel").mkdir(parents=True, exist_ok=True)
        (dest_dir / "current" / "panel" / "db.sqlite3").write_bytes((self.data_dir / "db.sqlite3").read_bytes())
        (dest_dir / "archive" / "2026-12-18_03-00-00").mkdir(parents=True, exist_ok=True)
        (dest_dir / "archive" / "2026-12-20_03-00-00").mkdir(parents=True, exist_ok=True)

        listed = list_remote_backup_archives(str(dest_dir))
        self.assertTrue(listed["ok"])
        self.assertTrue(listed["has_current_saves"])
        self.assertTrue(listed["has_current_db"])
        self.assertEqual(listed["archives"], ["2026-12-20_03-00-00", "2026-12-18_03-00-00"])

        # Verificação avulsa usando rclone real ou mockado (cópia local)
        (self.data_dir / "backup-status.json").write_text(
            json.dumps({"status": "ok", "dest": str(dest_dir), "verified": False}),
            encoding="utf-8",
        )

        def fake_rclone_copy(cmd, **_kwargs):
            src, dst = Path(cmd[2]), Path(cmd[3])
            dst.write_bytes(src.read_bytes())
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with patch("saves.services.backup_manager.shutil.which", return_value="/usr/bin/rclone"), patch(
            "saves.services.backup_manager.subprocess.run", side_effect=fake_rclone_copy
        ):
            verified = verify_external_backup_now(str(dest_dir))
            self.assertTrue(verified["verified"])
            self.assertTrue(verified["sample_verified"])
            self.assertEqual(verified["sqlite_integrity"], "ok")

        updated_status = json.loads((self.data_dir / "backup-status.json").read_text(encoding="utf-8"))
        self.assertTrue(updated_status["verified"])

    def test_backup_hub_endpoints_and_readonly_protection(self):
        url = reverse("saves:backup_hub")
        self.client.force_login(self.admin)

        # GET renderiza novos controles
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "S3 / R2 / B2")
        self.assertContains(page, "WebDAV / NAS")
        self.assertContains(page, "Baixar completo (.zip)")
        self.assertContains(page, "Frequência automática")

        # Salvar S3 + run_now=1
        with patch("saves.services.jobs.is_scanner_worker_alive", return_value=True):
            post_s3 = self.client.post(
                url,
                {
                    "action": "save_rclone_s3",
                    "remote_name": "myr2",
                    "s3_provider": "Cloudflare",
                    "bucket_path": "memcard-bk",
                    "region": "auto",
                    "endpoint": "https://acct.r2.cloudflarestorage.com",
                    "access_key_id": "AK123",
                    "secret_access_key": "SK456",
                    "run_now": "1",
                },
                follow=True,
            )
        self.assertEqual(post_s3.status_code, 200)
        self.assertEqual(get_setting("BACKUP_DEST", ""), "myr2:memcard-bk")
        self.assertTrue(BackgroundJob.objects.filter(job_type=BackgroundJob.JobType.BACKUP).exists())

        # Usar/remover remote
        self.client.post(
            url,
            {"action": "use_remote", "remote_name": "myr2", "remote_folder": "custom-dir"},
        )
        self.assertEqual(get_setting("BACKUP_DEST", ""), "myr2:custom-dir")

        self.client.post(url, {"action": "delete_remote", "remote_name": "myr2"})
        self.assertEqual(get_setting("BACKUP_DEST", ""), "")
        self.assertNotIn("myr2", get_panel_rclone_remotes())

        # Download ZIP completo
        zip_resp = self.client.get(reverse("saves:backup_download_full_zip"))
        self.assertEqual(zip_resp.status_code, 200)
        raw_zip = b"".join(zip_resp.streaming_content)
        with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("saves/retroarch/mario.srm", names)
            self.assertIn("panel/db.sqlite3", names)
            self.assertIn("manifest.json", names)

        # Download script PC (apenas POST)
        self.assertEqual(self.client.get(reverse("saves:backup_download_pc_script")).status_code, 405)
        sh_resp = self.client.post(
            reverse("saves:backup_download_pc_script"),
            {"local_dir": "~/hd-backup/memcard"},
        )
        self.assertEqual(sh_resp.status_code, 200)
        self.assertIn('filename="memcard-backup-pc.sh"', sh_resp["Content-Disposition"])
        self.assertIn("rclone sync memcard-backup-src:", sh_resp.content.decode("utf-8"))

        # Test & inspect via JSON
        local_dest = self.root / "ajax-dest"
        test_resp = self.client.post(reverse("saves:backup_test_dest"), {"dest": str(local_dest)})
        self.assertEqual(test_resp.status_code, 200)
        self.assertTrue(test_resp.json()["ok"])

        inspect_resp = self.client.post(reverse("saves:backup_inspect_remote"), {"dest": str(local_dest)})
        self.assertEqual(inspect_resp.status_code, 200)
        self.assertTrue(inspect_resp.json()["ok"])

        # Readonly bloqueado nos endpoints de escrita
        self.client.force_login(self.readonly)
        self.assertEqual(self.client.post(reverse("saves:backup_test_dest"), {"dest": str(local_dest)}).status_code, 403)
        self.assertEqual(self.client.post(reverse("saves:backup_inspect_remote"), {"dest": str(local_dest)}).status_code, 403)
        self.assertEqual(self.client.post(reverse("saves:backup_verify_now")).status_code, 403)
        self.assertEqual(self.client.post(reverse("saves:backup_download_pc_script")).status_code, 403)

    def test_onedrive_auto_discovers_drive_id_and_ui_matches_before_drive(self):
        # 1. Backend descobre drive_id/drive_type via Microsoft Graph
        mock_graph_resp = SimpleNamespace(
            status_code=200,
            json=lambda: {"id": "OD-DRIVE-98765", "driveType": "personal"},
        )
        with patch("saves.services.backup_manager.requests.get", return_value=mock_graph_resp) as mget:
            conf = save_rclone_remote_token(
                "onedrive",
                "onedrive",
                '{"access_token":"tok-od-123","refresh_token":"ref-od-456"}',
            )
        mget.assert_called_once()
        cp = configparser.RawConfigParser()
        cp.read(conf, encoding="utf-8")
        self.assertEqual(cp.get("onedrive", "type"), "onedrive")
        self.assertEqual(cp.get("onedrive", "drive_id"), "OD-DRIVE-98765")
        self.assertEqual(cp.get("onedrive", "drive_type"), "personal")
        self.assertTrue(get_panel_rclone_remotes()["onedrive"]["configured"])

        # 2. OneDrive sem drive_id aparece como incompleto (configured=False)
        cp.remove_option("onedrive", "drive_id")
        with conf.open("w", encoding="utf-8") as fh:
            cp.write(fh)
        self.assertFalse(get_panel_rclone_remotes()["onedrive"]["configured"])

        # 3. Fluxo HTTP POST /backup/ salva OneDrive e HTML checa "onedrive" antes de "drive"
        self.client.force_login(self.admin)
        page = self.client.get(reverse("saves:backup_hub"))
        html = page.content.decode("utf-8")
        od_pos = html.index('low.includes("onedrive")')
        gd_pos = html.index('low.includes("gdrive")')
        self.assertLess(od_pos, gd_pos)

        with patch("saves.services.backup_manager.requests.get", return_value=mock_graph_resp):
            post = self.client.post(
                reverse("saves:backup_hub"),
                {
                    "action": "save_rclone_token",
                    "backup_dest": "onedrive:memcard-backup",
                    "remote_name": "onedrive",
                    "remote_type": "onedrive",
                    "rclone_token": '{"access_token":"tok-od-123","refresh_token":"ref-od-456"}',
                },
                follow=True,
            )
        self.assertEqual(post.status_code, 200)
        self.assertEqual(get_setting("BACKUP_DEST", ""), "onedrive:memcard-backup")
        self.assertTrue(get_panel_rclone_remotes()["onedrive"]["configured"])

    def test_dockerfile_pins_official_rclone_and_onedrive_defensive_helpers(self):
        repo_root = Path(__file__).resolve().parents[2]
        dockerfile_text = (repo_root / "panel" / "Dockerfile").read_text(encoding="utf-8")
        compose_text = (repo_root / "docker-compose.yml").read_text(encoding="utf-8")

        digest = "rclone/rclone@sha256:62dae32d3bf7a5d665b6bdb184ae8a154f94a4ef3481de0172d9f25768166134"
        self.assertIn(digest, compose_text)
        self.assertIn(f"FROM {digest} AS rclone-bin", dockerfile_text)
        self.assertIn("COPY --from=rclone-bin /usr/local/bin/rclone /usr/local/bin/rclone", dockerfile_text)
        self.assertIn("ca-certificates", dockerfile_text)
        apt_line = next(line for line in dockerfile_text.splitlines() if "apt-get install" in line)
        self.assertNotIn("rclone", apt_line)

        # Limpa client_id/client_secret antigos ao re-salvar sem eles
        mock_graph_resp = SimpleNamespace(
            status_code=200,
            json=lambda: {"id": "OD-DRIVE-111", "driveType": "personal"},
        )
        with patch("saves.services.backup_manager.requests.get", return_value=mock_graph_resp):
            conf = save_rclone_remote_token(
                "onedrive",
                "onedrive",
                '{"access_token":"tok-1","refresh_token":"ref-1"}',
                client_id="old-cid",
                client_secret="old-csec",
            )
            cp = configparser.RawConfigParser()
            cp.read(conf, encoding="utf-8")
            self.assertEqual(cp.get("onedrive", "client_id"), "old-cid")
            self.assertEqual(cp.get("onedrive", "client_secret"), "old-csec")

            save_rclone_remote_token(
                "onedrive",
                "onedrive",
                '{"access_token":"tok-2","refresh_token":"ref-2"}',
            )
            cp = configparser.RawConfigParser()
            cp.read(conf, encoding="utf-8")
            self.assertFalse(cp.has_option("onedrive", "client_id"))
            self.assertFalse(cp.has_option("onedrive", "client_secret"))

        # get_rclone_version
        with patch("saves.services.backup_manager.shutil.which", return_value="/usr/local/bin/rclone"), patch(
            "saves.services.backup_manager.subprocess.run",
            return_value=SimpleNamespace(
                returncode=0,
                stdout="rclone v1.69.1\n- os/version: debian 12\n",
                stderr="",
            ),
        ):
            self.assertEqual(get_rclone_version(), "rclone v1.69.1")
        with patch("saves.services.backup_manager.shutil.which", return_value=None):
            self.assertEqual(get_rclone_version(), "")

        # Dica acionável em erro OneDrive multipart unauthenticated (sem vazar segredo)
        save_runtime_settings({"setting_BACKUP_DEST": "onedrive:memcard-backup"})
        with patch("shutil.which", return_value="/usr/local/bin/rclone"), patch(
            "saves.services.maintenance.subprocess.run",
            return_value=SimpleNamespace(
                returncode=1,
                stdout="",
                stderr=(
                    "Failed to cancel multipart upload: unauthenticated: Unauthenticated "
                    "Bearer super-secret-tok-777"
                ),
            ),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                run_external_backup()
        msg = str(ctx.exception)
        self.assertIn("docker compose up -d --build panel scanner", msg)
        self.assertNotIn("super-secret-tok-777", msg)

    def test_archive_retention_uses_two_step_delete_and_rmdirs_leave_root(self):
        dest_dir = self.root / "retention-dest"
        save_runtime_settings({"setting_BACKUP_DEST": str(dest_dir)})

        # Asserções mockadas dos argumentos exatos e tratamento do código 3 (archive/ ausente)
        with override_settings(BACKUP_ARCHIVE_KEEP_DAYS=30, BACKUP_VERIFY_AFTER=False):
            calls: list[list[str]] = []

            def fake_run_missing_archive(cmd, **_kwargs):
                calls.append(cmd)
                if len(cmd) > 1 and cmd[1] == "delete":
                    return SimpleNamespace(returncode=3, stdout="", stderr="directory not found")
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            with patch("shutil.which", return_value="/usr/local/bin/rclone"), patch(
                "saves.services.maintenance.subprocess.run",
                side_effect=fake_run_missing_archive,
            ):
                res_missing = run_external_backup()
            self.assertEqual(res_missing["status"], "ok")
            delete_calls = [c for c in calls if len(c) > 1 and c[1] == "delete"]
            rmdirs_calls = [c for c in calls if len(c) > 1 and c[1] == "rmdirs"]
            self.assertEqual(len(delete_calls), 1)
            self.assertNotIn("--rmdirs", delete_calls[0])
            self.assertEqual(delete_calls[0][2], f"{dest_dir}/archive")
            self.assertEqual(rmdirs_calls, [])

            calls.clear()

            def fake_run_ok(cmd, **_kwargs):
                calls.append(cmd)
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            with patch("shutil.which", return_value="/usr/local/bin/rclone"), patch(
                "saves.services.maintenance.subprocess.run",
                side_effect=fake_run_ok,
            ):
                res_ok = run_external_backup()
            self.assertEqual(res_ok["status"], "ok")
            delete_calls = [c for c in calls if len(c) > 1 and c[1] == "delete"]
            rmdirs_calls = [c for c in calls if len(c) > 1 and c[1] == "rmdirs"]
            self.assertEqual(len(delete_calls), 1)
            self.assertNotIn("--rmdirs", delete_calls[0])
            self.assertEqual(
                rmdirs_calls,
                [["/usr/local/bin/rclone", "rmdirs", f"{dest_dir}/archive", "--leave-root"]],
            )

        # Integração real com rclone local quando disponível no ambiente
        if not shutil.which("rclone"):
            return

        real_dest = self.root / "retention-real-dest"
        save_runtime_settings({"setting_BACKUP_DEST": str(real_dest)})
        with override_settings(BACKUP_ARCHIVE_KEEP_DAYS=30, BACKUP_VERIFY_AFTER=False):
            first = run_external_backup()
            self.assertEqual(first["status"], "ok")

            # Cria um arquivo expirado (> 60 dias) em archive/
            old_dir = real_dest / "archive" / "2020-01-01_00-00-00" / "panel"
            old_dir.mkdir(parents=True, exist_ok=True)
            old_file = old_dir / "old.dat"
            old_file.write_bytes(b"OLD-ARCHIVE-ENTRY")
            old_ts = time.time() - (60 * 86400)
            os.utime(old_file, (old_ts, old_ts))

            # 2ª execução gera archive/<stamp>/panel/db.sqlite3 recente via --backup-dir
            second = run_external_backup()
            self.assertEqual(second["status"], "ok")

        # Arquivo antigo e sua pasta vazia devem ter sido removidos
        self.assertFalse(old_file.exists())
        self.assertFalse((real_dest / "archive" / "2020-01-01_00-00-00").exists())
        # Arquivo recente dentro de archive/ deve permanecer intacto
        archive_root = real_dest / "archive"
        self.assertTrue(archive_root.is_dir())
        recent_dbs = list(archive_root.glob("*/panel/db.sqlite3"))
        self.assertEqual(len(recent_dbs), 1)
