import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.test import override_settings

from saves.models import AppSetting
from saves.services.crypto import decrypt_secret, encrypt_secret, is_encrypted_secret
from saves.services.runtime_settings import SETTING_SPECS


class Command(BaseCommand):
    help = (
        "Recriptografa atomicamente os segredos do AppSetting com uma nova chave. "
        "Exige backup externo confirmado e reinício imediato dos containers."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--backup-confirmed",
            action="store_true",
            help="Confirma que o backup externo foi executado e verificado antes da rotação.",
        )

    def handle(self, *args, **options):
        if not options["backup_confirmed"]:
            raise CommandError(
                "Execute e verifique um backup externo e repita com --backup-confirmed."
            )

        new_key = os.environ.get("NEW_SETTINGS_ENCRYPTION_KEY", "").strip()
        if len(new_key) < 32:
            raise CommandError(
                "Defina NEW_SETTINGS_ENCRYPTION_KEY com pelo menos 32 caracteres aleatórios."
            )

        old_key = str(
            getattr(settings, "SETTINGS_ENCRYPTION_KEY", "") or settings.SECRET_KEY
        ).strip()
        if new_key == old_key:
            raise CommandError("A nova chave deve ser diferente da chave atual.")

        secret_keys = [spec.key for spec in SETTING_SPECS if spec.secret]
        migrated = 0
        try:
            with transaction.atomic():
                rows = list(
                    AppSetting.objects.select_for_update().filter(key__in=secret_keys)
                )
                decrypted = [
                    (
                        row,
                        decrypt_secret(row.value)
                        if is_encrypted_secret(row.value)
                        else row.value,
                    )
                    for row in rows
                ]

                with override_settings(SETTINGS_ENCRYPTION_KEY=new_key):
                    for row, plaintext in decrypted:
                        if not plaintext:
                            continue
                        row.value = encrypt_secret(plaintext)
                        if decrypt_secret(row.value) != plaintext:
                            raise ValueError("Falha na verificação de um segredo recriptografado.")
                        row.save(update_fields=["value", "updated_at"])
                        migrated += 1
        except Exception as exc:
            raise CommandError(
                "Rotação cancelada; a transação foi revertida. "
                "Verifique se SETTINGS_ENCRYPTION_KEY atual está correta."
            ) from exc

        self.stdout.write(
            self.style.SUCCESS(
                f"{migrated} segredo(s) recriptografado(s) atomicamente. "
                "Atualize SETTINGS_ENCRYPTION_KEY e reinicie painel e scanner antes "
                "de permitir novas requisições."
            )
        )
