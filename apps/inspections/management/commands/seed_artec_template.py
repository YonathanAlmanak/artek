"""Commande Django d'initialisation du référentiel d'inspection ARTEFACT_STANDARD v1."""

from django.core.management.base import BaseCommand

from apps.inspections.services import seed_artec_standard_template


class Command(BaseCommand):
    help = "Initialise la grille Artefact Standard v1 (23 points Noyau + 13 modules versionnés)."

    def handle(self, *args, **options):
        template = seed_artec_standard_template()
        total = template.points.count()
        active = template.points.filter(is_active=True).count()
        self.stdout.write(
            self.style.SUCCESS(
                f"Grille {template.code} v{template.version} prête : "
                f"{total} points chargés ({active} actifs MVP, {total - active} Vague 2 planifiés)."
            )
        )
