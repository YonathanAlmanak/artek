"""Commande Django pour préparer un dossier pilote (paramétrable hors Git, Loi 25)."""

from django.core.management.base import BaseCommand

from apps.accounts.services import seed_pilot_dossier


class Command(BaseCommand):
    help = "Initialise les rôles et un dossier pilote en statut ONBOARDING."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reference-code",
            default="P-0001-chalet-pilote",
            help="Code de référence de la propriété (ex. P-0001-ste-emelie).",
        )
        parser.add_argument(
            "--property-name",
            default="Chalet Pilote",
            help="Nom d'usage de la propriété.",
        )
        parser.add_argument(
            "--municipality",
            default="Sainte-Émélie-de-l'Énergie",
            help="Municipalité de la propriété.",
        )
        parser.add_argument(
            "--owner-first-name",
            default="Camille",
            help="Prénom du propriétaire.",
        )
        parser.add_argument(
            "--owner-last-name",
            default="Lavoie",
            help="Nom du propriétaire.",
        )
        parser.add_argument(
            "--owner-email",
            default="proprietaire@pilot.artec.local",
            help="Courriel de connexion du propriétaire.",
        )
        parser.add_argument(
            "--steward-email",
            default="intendant@artec.local",
            help="Courriel de connexion de l'intendant principal.",
        )

    def handle(self, *args, **options):
        result = seed_pilot_dossier(
            reference_code=options["reference_code"],
            property_name=options["property_name"],
            municipality=options["municipality"],
            owner_first_name=options["owner_first_name"],
            owner_last_name=options["owner_last_name"],
            owner_email=options["owner_email"],
            steward_email=options["steward_email"],
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Pilote initialisé : {result['property'].reference_code} "
                f"(Propriétaire: {result['owner'].email}, Intendant: {result['steward'].email})"
            )
        )
