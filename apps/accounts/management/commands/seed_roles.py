"""Commande Django pour initialiser les 6 rôles standard ARTEC."""

from django.core.management.base import BaseCommand

from apps.accounts.services import seed_default_roles


class Command(BaseCommand):
    help = "Initialise ou met à jour les 6 rôles du référentiel ARTEC."

    def handle(self, *args, **options):
        roles = seed_default_roles()
        self.stdout.write(
            self.style.SUCCESS(f"{len(roles)} rôles ARTEC initialisés avec succès.")
        )
