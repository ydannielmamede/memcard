from pathlib import Path

from django.conf import settings as django_settings
from django.db import models
from django.utils.text import slugify


class Device(models.Model):
    name = models.CharField(max_length=50, unique=True)
    slug = models.SlugField(max_length=60, unique=True, blank=True)
    notes = models.CharField(max_length=200, blank=True)
    webdav_username = models.CharField(max_length=64, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Dispositivo"
        verbose_name_plural = "Dispositivos"

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class Game(models.Model):
    name = models.CharField(max_length=200)
    canonical_key = models.CharField(max_length=255, db_index=True)
    platform = models.CharField(max_length=50, db_index=True)
    core = models.CharField(max_length=80, blank=True)
    cover = models.ImageField(upload_to="covers/", blank=True)
    cover_source_id = models.CharField(max_length=64, blank=True)
    cover_checked_at = models.DateTimeField(null=True, blank=True)
    banner = models.ImageField(upload_to="banners/", blank=True)
    banner_source_id = models.CharField(max_length=64, blank=True)
    banner_checked_at = models.DateTimeField(null=True, blank=True)
    is_favorite = models.BooleanField(default=False, db_index=True)
    retention_keep_override = models.PositiveIntegerField(null=True, blank=True)
    conflict_policy = models.CharField(
        max_length=20,
        choices=[
            ("ask", "Perguntar sempre"),
            ("prefer_pc", "Preferir PC (Windows / Proton)"),
            ("prefer_switch", "Preferir nuvem (Recompilados)"),
            ("prefer_android", "Preferir Android"),
            ("prefer_newest", "Mais recente (manual)"),
        ],
        default="ask",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Jogo"
        verbose_name_plural = "Jogos"
        constraints = [
            models.UniqueConstraint(
                fields=["canonical_key", "platform"],
                name="uniq_game_canonical_platform",
            )
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.platform})"


class SaveVersion(models.Model):
    class Kind(models.TextChoices):
        SRM = "srm", "Save de bateria / Memory Card"
        STATE = "state", "Save State"
        JKSV = "jksv", "Nativos / Recompilados"
        PC = "pc", "Windows / PC (Ludusavi)"
        ANDROID = "android", "Android Nativo"
        STANDALONE = "standalone", "Emulador Standalone"
        DELETED = "deleted", "Cópia preservada (deleted/)"
        OTHER = "other", "Outro"

    class IntegrityStatus(models.TextChoices):
        OK = "ok", "Íntegro"
        WARNING = "warning", "Suspeito"
        CORRUPT = "corrupt", "Corrompido / Zerado"

    game = models.ForeignKey(
        Game, on_delete=models.CASCADE, related_name="versions"
    )
    device = models.ForeignKey(
        Device,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="versions",
    )
    relative_path = models.CharField(max_length=500, db_index=True)
    origin_path = models.CharField(max_length=500, blank=True, db_index=True)
    sha256 = models.CharField(max_length=64, db_index=True)
    size = models.PositiveBigIntegerField()
    modified_at = models.DateTimeField(db_index=True)
    detected_at = models.DateTimeField(auto_now_add=True, db_index=True)
    kind = models.CharField(
        max_length=20, choices=Kind.choices, default=Kind.SRM, db_index=True
    )
    is_deleted_copy = models.BooleanField(default=False, db_index=True)
    archived_path = models.CharField(max_length=500, blank=True)
    screenshot_path = models.CharField(max_length=500, blank=True)
    pinned = models.BooleanField(default=False, db_index=True)
    note = models.CharField(max_length=240, blank=True)
    integrity_status = models.CharField(
        max_length=16,
        choices=IntegrityStatus.choices,
        default=IntegrityStatus.OK,
        db_index=True,
    )
    integrity_detail = models.CharField(max_length=300, blank=True)
    pruned_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-modified_at", "-detected_at"]
        verbose_name = "Versão de Save"
        verbose_name_plural = "Versões de Save"
        indexes = [
            models.Index(fields=["relative_path", "-modified_at"]),
            models.Index(fields=["origin_path", "-modified_at"]),
            models.Index(fields=["relative_path", "sha256"]),
            models.Index(fields=["game", "-modified_at", "-id"]),
            models.Index(fields=["relative_path", "is_deleted_copy", "-detected_at"]),
        ]

    @property
    def short_hash(self) -> str:
        return self.sha256[:12]

    @property
    def filename(self) -> str:
        return Path(self.relative_path).name

    @property
    def canonical_target_path(self) -> str:
        return self.origin_path or self.relative_path

    def __str__(self) -> str:
        return f"{self.game.name} [{self.kind}] {self.short_hash}"


class TrackedFile(models.Model):
    """Cache de tamanho e mtime para pular arquivos inalterados sem recalcular SHA-256."""

    relative_path = models.CharField(max_length=500, unique=True)
    size = models.PositiveBigIntegerField()
    mtime_ns = models.BigIntegerField()
    last_sha256 = models.CharField(max_length=64)
    last_seen_at = models.DateTimeField(auto_now=True)
    missing = models.BooleanField(default=False)

    class Meta:
        verbose_name = "Arquivo Rastreado"
        verbose_name_plural = "Arquivos Rastreados"

    def __str__(self) -> str:
        return self.relative_path


class Conflict(models.Model):
    class Reason(models.TextChoices):
        TWO_HASHES = (
            "dois_hashes",
            "Dois dispositivos enviaram versões diferentes em intervalo curto",
        )
        OLDER_OVERWRITE = (
            "sobrescrita_antiga",
            "Versão mais antiga sobrescreveu save recente",
        )
        DELETED_COPY = "copia_em_deleted", "Cópia preservada em deleted/"
        SYNC_CONFLICT = "sync_conflict", "Arquivo de conflito de sincronização"
        SWITCH_CONFLICT = "switch_conflict", "Divergência Nativos / Recompilados"
        PC_CONFLICT = "pc_conflict", "Divergência entre PCs (Ludusavi)"
        ANDROID_CONFLICT = "android_conflict", "Divergência Android"

    game = models.ForeignKey(
        Game, on_delete=models.CASCADE, related_name="conflicts"
    )
    relative_path = models.CharField(max_length=500, db_index=True)
    versions = models.ManyToManyField(SaveVersion, related_name="conflicts")
    reason = models.CharField(max_length=30, choices=Reason.choices)
    detected_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True, db_index=True)
    chosen = models.ForeignKey(
        SaveVersion,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    resolution_note = models.CharField(max_length=300, blank=True)
    resolution_reason = models.CharField(max_length=40, blank=True, db_index=True)
    convergence_status = models.CharField(
        max_length=20,
        choices=[
            ("open", "Aberto"),
            ("pending", "Aguardando convergência"),
            ("converged", "Convergido"),
            ("reverted", "Desfeito"),
        ],
        default="open",
        db_index=True,
    )
    pre_restore_snapshot = models.CharField(max_length=500, blank=True)
    converged_at = models.DateTimeField(null=True, blank=True)
    notified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["resolved_at", "-detected_at"]
        verbose_name = "Conflito"
        verbose_name_plural = "Conflitos"
        indexes = [
            models.Index(fields=["resolved_at", "-detected_at"]),
        ]

    @property
    def is_open(self) -> bool:
        return self.resolved_at is None

    def __str__(self) -> str:
        state = "aberto" if self.is_open else "resolvido"
        return f"Conflito ({state}): {self.game.name} — {self.relative_path}"


class ScanRun(models.Model):
    class Status(models.TextChoices):
        RUNNING = "running", "Em execução"
        OK = "ok", "Concluída"
        ERROR = "error", "Erro"

    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.RUNNING
    )
    files_seen = models.PositiveIntegerField(default=0)
    files_hashed = models.PositiveIntegerField(default=0)
    files_skipped = models.PositiveIntegerField(default=0)
    files_ignored = models.PositiveIntegerField(default=0)
    bytes_processed = models.PositiveBigIntegerField(default=0)
    new_versions = models.PositiveIntegerField(default=0)
    conflicts_opened = models.PositiveIntegerField(default=0)
    error_message = models.TextField(blank=True)

    class Meta:
        ordering = ["-started_at"]
        verbose_name = "Varredura"
        verbose_name_plural = "Varreduras"

    @property
    def duration_seconds(self) -> float | None:
        if self.finished_at is None:
            return None
        return max(0.0, (self.finished_at - self.started_at).total_seconds())

    def __str__(self) -> str:
        return f"Varredura #{self.pk} ({self.status})"


class AlertState(models.Model):
    """Persiste o último disparo de alertas periódicos (cooldown anti-spam)."""

    key = models.CharField(max_length=80, unique=True)
    last_sent_at = models.DateTimeField(null=True, blank=True)
    last_payload = models.CharField(max_length=255, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["key"]
        verbose_name = "Estado de Alerta"
        verbose_name_plural = "Estados de Alerta"

    def __str__(self) -> str:
        return f"{self.key} ({self.last_sent_at or 'nunca'})"


class GameAlias(models.Model):
    """Mapeia canonical_key + plataforma antigos/alternativos para um Game após renomear ou mesclar."""

    canonical_key = models.CharField(max_length=255, db_index=True)
    platform = models.CharField(max_length=50, db_index=True)
    game = models.ForeignKey(Game, on_delete=models.CASCADE, related_name="aliases")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["platform", "canonical_key"]
        verbose_name = "Alias de Jogo"
        verbose_name_plural = "Aliases de Jogos"
        constraints = [
            models.UniqueConstraint(
                fields=["canonical_key", "platform"],
                name="uniq_game_alias_canonical_platform",
            )
        ]

    def __str__(self) -> str:
        return f"{self.canonical_key} ({self.platform}) -> {self.game.name}"


class IgnoreRule(models.Model):
    """Regra configurável de exclusão de arquivos/pastas (extensão, prefixo de pasta ou glob)."""

    pattern = models.CharField(max_length=200, unique=True)
    notes = models.CharField(max_length=200, blank=True)
    enabled = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pattern"]
        verbose_name = "Regra de Exclusão"
        verbose_name_plural = "Regras de Exclusão"

    def __str__(self) -> str:
        state = "ativa" if self.enabled else "inativa"
        return f"{self.pattern} ({state})"


class TitleSerial(models.Model):
    """Mapeamento editável de serial/Title ID (PS2, PS1, PSP, Switch) para nome real do jogo."""

    serial = models.CharField(max_length=64, unique=True, db_index=True)
    title = models.CharField(max_length=200)
    platform = models.CharField(max_length=50, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["serial"]
        verbose_name = "Serial de Título"
        verbose_name_plural = "Seriais de Títulos"

    def save(self, *args, **kwargs):
        self.serial = self.serial.strip().upper()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.serial} -> {self.title}"


class AppSetting(models.Model):
    """Sobrescrita em tempo de execução de configurações do .env editadas pelo painel web."""

    key = models.CharField(max_length=80, unique=True, db_index=True)
    value = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["key"]
        verbose_name = "Configuração do Painel"
        verbose_name_plural = "Configurações do Painel"

    def __str__(self) -> str:
        return self.key


class DevicePairing(models.Model):
    """Short-lived desktop/WebDAV pairing; bearer secret stored only as SHA-256 digest."""

    class Kind(models.TextChoices):
        DESKTOP = "desktop", "Desktop"
        ANDROID = "android", "Android"
        WEBDAV = "webdav", "WebDAV"

    kind = models.CharField(
        max_length=16, choices=Kind.choices, default=Kind.DESKTOP, db_index=True
    )
    code_hash = models.CharField(max_length=64, unique=True, db_index=True)
    polling_secret_hash = models.CharField(max_length=64, unique=True, db_index=True)
    device_name = models.CharField(max_length=80)
    approved_by = models.ForeignKey(
        django_settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="approved_pairings",
    )
    device = models.ForeignKey(
        Device,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="pairings",
    )
    api_token = models.ForeignKey(
        "ApiToken",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="pairings",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    consumed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        indexes = [models.Index(fields=["expires_at", "approved_at"])]


class ApiToken(models.Model):
    """Token de API com escopos (scan, agent, readonly, write, admin) armazenado apenas como hash SHA-256."""

    VALID_SCOPES = ("scan", "agent", "readonly", "write", "admin")

    name = models.CharField(max_length=80)
    prefix = models.CharField(max_length=16, db_index=True)
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    scopes = models.CharField(max_length=120, default="scan")
    device = models.ForeignKey(
        Device,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="api_tokens",
    )
    created_by = models.ForeignKey(
        django_settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="api_tokens",
    )
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Token de API"
        verbose_name_plural = "Tokens de API"

    @property
    def is_active(self) -> bool:
        return self.revoked_at is None

    @property
    def scope_list(self) -> list[str]:
        return [s.strip().lower() for s in (self.scopes or "").split(",") if s.strip()]

    def has_scope(self, scope: str) -> bool:
        return self.is_active and scope.strip().lower() in self.scope_list

    def __str__(self) -> str:
        state = "ativo" if self.is_active else "revogado"
        return f"{self.name} ({self.prefix}… · {state})"


class UserAccessProfile(models.Model):
    """Perfil de segurança por usuário: papel (Admin vs Somente Leitura) e 2FA (TOTP)."""

    class Role(models.TextChoices):
        ADMIN = "admin", "Administrador"
        READONLY = "readonly", "Somente leitura"

    user = models.OneToOneField(
        django_settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="access_profile",
    )
    role = models.CharField(
        max_length=16,
        choices=Role.choices,
        default=Role.ADMIN,
        db_index=True,
    )
    totp_secret_encrypted = models.TextField(blank=True)
    totp_enabled = models.BooleanField(default=False, db_index=True)
    totp_confirmed_at = models.DateTimeField(null=True, blank=True)
    totp_last_used_step = models.BigIntegerField(null=True, blank=True)
    recovery_codes_json = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["user__username"]
        verbose_name = "Perfil de Acesso"
        verbose_name_plural = "Perfis de Acesso"

    @property
    def is_readonly(self) -> bool:
        if getattr(self.user, "is_superuser", False):
            return False
        return self.role == self.Role.READONLY

    def __str__(self) -> str:
        return f"{self.user.username} ({self.get_role_display()})"


class AuditEvent(models.Model):
    """Registro auditável de ações sensíveis realizadas no painel web."""

    class Action(models.TextChoices):
        SAVE_RESTORE = "save_restore", "Restauração de save"
        SAVE_DELETE = "save_delete", "Exclusão de save"
        SAVE_UPLOAD = "save_upload", "Upload manual de save"
        CONFLICT_RESOLVE = "conflict_resolve", "Resolução de conflito"
        REVEAL_PASSWORD = "reveal_password", "Revelação de senha WebDAV"
        SETTINGS_CHANGE = "settings_change", "Alteração de configurações"
        STORAGE_MAINTENANCE = "storage_maintenance", "Manutenção de armazenamento"
        GAME_RENAME = "game_rename", "Renomeação de jogo"
        GAME_MERGE = "game_merge", "Mesclagem de jogos"
        WEBDAV_USER = "webdav_user", "Credencial WebDAV"
        API_TOKEN = "api_token", "Token de API"
        DEVICE_PAIRING = "device_pairing", "Pareamento de dispositivo"
        USER_ROLE = "user_role", "Usuário / Permissão"
        TOTP_CHANGE = "totp_change", "2FA (TOTP)"
        LOGIN_2FA = "login_2fa", "Verificação 2FA"

    actor = models.ForeignKey(
        django_settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_events",
    )
    actor_username = models.CharField(max_length=150, blank=True, db_index=True)
    action = models.CharField(max_length=40, choices=Action.choices, db_index=True)
    target = models.CharField(max_length=255, blank=True)
    detail = models.TextField(blank=True)
    ip_address = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Evento de Auditoria"
        verbose_name_plural = "Eventos de Auditoria"

    def __str__(self) -> str:
        who = self.actor_username or "sistema"
        return f"[{self.action}] {who}: {self.target}"


class BackgroundJob(models.Model):
    """Fila persistente de jobs assíncronos processados pelo worker memcard-scanner."""

    class JobType(models.TextChoices):
        SCAN = "scan", "Varredura de saves"
        FETCH_COVER = "fetch_cover", "Buscar capa de jogo"
        FETCH_COVERS_ALL = "fetch_covers_all", "Buscar capas ausentes"
        PRUNE = "prune", "Retenção e GC de snapshots"
        VERIFY_SNAPSHOTS = "verify_snapshots", "Verificação de integridade dos snapshots"
        BACKUP = "backup", "Backup externo do servidor"

    class Status(models.TextChoices):
        PENDING = "pending", "Na fila"
        RUNNING = "running", "Em execução"
        OK = "ok", "Concluído"
        ERROR = "error", "Erro"

    job_type = models.CharField(max_length=32, choices=JobType.choices, db_index=True)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    payload_json = models.TextField(blank=True, default="{}")
    progress_pct = models.PositiveSmallIntegerField(default=0)
    progress_message = models.CharField(max_length=255, blank=True)
    result_summary = models.TextField(blank=True)
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    started_at = models.DateTimeField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True, db_index=True)
    lease_until = models.DateTimeField(null=True, blank=True, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=1)
    last_error_kind = models.CharField(max_length=80, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Job em Segundo Plano"
        verbose_name_plural = "Jobs em Segundo Plano"
        indexes = [
            models.Index(fields=["status", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"Job #{self.pk} [{self.job_type}] ({self.status})"


class SaveSet(models.Model):
    """Account/game/player/profile/format binding, independent of device paths."""

    key = models.CharField(max_length=64, primary_key=True)
    binding = models.JSONField()
    head = models.ForeignKey(
        "SaveSetRevision", null=True, on_delete=models.PROTECT, related_name="+"
    )


class SaveSetRevision(models.Model):
    """Immutable proposal and original receipt, including rejected concurrent proposals."""

    id = models.UUIDField(primary_key=True)
    collection = models.ForeignKey(SaveSet, on_delete=models.PROTECT, related_name="revisions")
    device_id = models.PositiveBigIntegerField()
    operation = models.UUIDField()
    manifest = models.JSONField()
    content_id = models.CharField(max_length=64)
    head_at_decision = models.UUIDField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["collection", "device_id", "operation"], name="unique_set_publication"
            )
        ]


class SaveSetChunk(models.Model):
    """Kept inside the same transaction and database backup as the revision."""

    revision = models.ForeignKey(SaveSetRevision, on_delete=models.PROTECT, related_name="chunks")
    position = models.PositiveIntegerField()
    data = models.BinaryField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["revision", "position"], name="unique_set_chunk")
        ]


class SaveSetConfirmation(models.Model):
    revision = models.ForeignKey(
        SaveSetRevision, on_delete=models.PROTECT, related_name="confirmations"
    )
    device_id = models.PositiveBigIntegerField()
    applied_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["revision", "device_id"], name="unique_set_confirmation")
        ]
