from django.apps import AppConfig
from django.db.backends.signals import connection_created


def _configure_sqlite(sender, connection, **kwargs):
    if connection.vendor == "sqlite":
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA busy_timeout=30000;")
            cursor.execute("PRAGMA foreign_keys=ON;")
            try:
                cursor.execute("PRAGMA journal_mode=WAL;")
            except Exception:
                pass
            try:
                cursor.execute("PRAGMA synchronous=NORMAL;")
            except Exception:
                pass
            for pragma in (
                "PRAGMA cache_size=-32000;",
                "PRAGMA temp_store=MEMORY;",
                "PRAGMA mmap_size=134217728;",
            ):
                try:
                    cursor.execute(pragma)
                except Exception:
                    pass


class SavesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "saves"
    verbose_name = "MemCard Saves"

    def ready(self):
        connection_created.connect(
            _configure_sqlite,
            dispatch_uid="memcard_configure_sqlite",
        )
