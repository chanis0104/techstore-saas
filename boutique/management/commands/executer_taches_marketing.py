from django.core.management.base import BaseCommand

from boutique.services_marketing import executer_taches_dues


class Command(BaseCommand):
    help = "Exécute les tâches marketing planifiées dues."

    def add_arguments(self, parser):
        parser.add_argument("--limite", type=int, default=50)

    def handle(self, *args, **options):
        res = executer_taches_dues(limite=options["limite"])
        self.stdout.write(
            f"Terminé: {res['termine']}, Échecs: {res['echecs']}"
        )
