from django.db import models


class DemoSeed(models.Model):
    """Ownership ledger for the optional, organization-scoped demo dataset."""

    organization = models.OneToOneField('organizations.Organization', on_delete=models.CASCADE, related_name='+')
    rows = models.JSONField(default=dict)
    stamps = models.JSONField(default=dict)
    artifact_keys = models.JSONField(default=list)
    counts = models.JSONField(default=dict)

    class Meta:
        db_table = 'mzs_demo_seed'
