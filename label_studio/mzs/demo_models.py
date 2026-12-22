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


class DemoSeedRow(models.Model):
    """A claim on one row lifetime. Database triggers revoke it on deletion or ID reuse."""

    seed = models.ForeignKey(DemoSeed, on_delete=models.CASCADE, related_name='claims')
    table_name = models.CharField(max_length=63)
    object_id = models.CharField(max_length=64)
    relationships = models.JSONField()

    class Meta:
        db_table = 'mzs_demo_seed_row'
        constraints = [models.UniqueConstraint(fields=['table_name', 'object_id'], name='mzs_demo_seed_row_identity')]
