from django.db.models.signals import post_save
from django.dispatch import receiver
from organizations.models import Organization

from .services import seed_organization


@receiver(post_save, sender=Organization, dispatch_uid='mzs_seed_organization')
def seed_access_catalog(sender, instance, created, raw, using, **kwargs):
    if created and not raw:
        seed_organization(instance.pk, using)
