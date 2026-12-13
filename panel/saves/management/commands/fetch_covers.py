from django.conf import settings
from django.core.management.base import BaseCommand

from saves.models import Game
from saves.services.covers import fetch_cover_for_game, fetch_missing_covers


class Command(BaseCommand):
    help = "Busca capas dos jogos no SteamGridDB e salva localmente (Fase 8d)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--game-id",
            type=int,
            default=None,
            help="Busca a capa apenas de um jogo específico.",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Refaz a busca mesmo para jogos que já têm capa ou já foram verificados.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=25,
            help="Número máximo de jogos consultados por execução (padrão: 25).",
        )

    def handle(self, *args, **options):
        if not settings.STEAMGRIDDB_API_KEY:
            self.stdout.write(
                self.style.WARNING(
                    "STEAMGRIDDB_API_KEY não configurada. Defina a variável de ambiente para buscar capas."
                )
            )
            return

        if options["game_id"]:
            game = Game.objects.filter(pk=options["game_id"]).first()
            if not game:
                self.stdout.write(self.style.ERROR("Jogo não encontrado."))
                return
            ok = fetch_cover_for_game(game, force=options["force"])
            if ok:
                self.stdout.write(self.style.SUCCESS(f"Capa baixada para {game.name}."))
            else:
                self.stdout.write(f"Nenhuma capa encontrada para {game.name}.")
            return

        downloaded, checked = fetch_missing_covers(
            force=options["force"], limit=options["limit"]
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Capas atualizadas: {downloaded} baixada(s) de {checked} jogo(s) verificado(s)."
            )
        )
