from django.core.management.base import BaseCommand
from boutique.services_marketing import executer_taches_dues


class Command(BaseCommand):
    help = "Exécute les tâches marketing planifiées dues (MVP 0 €)."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=20)

    def handle(self, *args, **options):
        stats = executer_taches_dues(limite=options["limit"])
        self.stdout.write(
            self.style.SUCCESS(
                f"Terminé: {stats['termine']} | Échecs: {stats['echec']}"
            )
        )
