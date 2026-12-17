"""Create the SSSOM blob container if it doesn't exist.

For local development (Azurite) only. On Azure the container is created by
hand (see infra/README.md, step 3), and prod reuses Mapper's existing one.
"""

from azure.core.exceptions import ResourceExistsError
from django.conf import settings
from django.core.management.base import BaseCommand

from storage.service import blob_service_client


class Command(BaseCommand):
    help = "Create the REGISTRY_SSSOM_CONTAINER blob container (local development)."

    def handle(self, *args, **options):
        name = settings.REGISTRY_SSSOM_CONTAINER
        try:
            blob_service_client().create_container(name)
            self.stdout.write(f"created container {name}")
        except ResourceExistsError:
            self.stdout.write(f"container {name} already exists")
