from uuid import uuid4

from django.db import models


class Delivery(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    org = models.ForeignKey("organizations.Organization", on_delete=models.CASCADE)
    # Retain historical identity when an original project or actor is removed.
    project_id = models.PositiveBigIntegerField(db_index=True)
    job = models.OneToOneField("mzs.Job", related_name="delivery", on_delete=models.CASCADE)
    created_by = models.ForeignKey("users.User", null=True, on_delete=models.SET_NULL, related_name="+")
    name = models.CharField(max_length=255)
    format = models.CharField(max_length=32)
    task_count = models.PositiveIntegerField()
    selection = models.JSONField()
    include_media = models.BooleanField()
    snapshot_key = models.CharField(max_length=128, blank=True)
    snapshot_expires_at = models.DateTimeField(null=True)
    captured_at = models.DateTimeField(null=True)
    deleted_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "mzs_delivery"
        indexes = [models.Index(fields=["org", "-created_at", "-id"])]


class DeliveryFile(models.Model):
    delivery = models.ForeignKey(Delivery, related_name="files", on_delete=models.CASCADE)
    kind = models.CharField(max_length=8, choices=[("package", "Package"), ("manifest", "Manifest")])
    attempt = models.PositiveIntegerField()
    storage_key = models.CharField(max_length=160)
    size_bytes = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64)
    filename = models.CharField(max_length=128)
    content_type = models.CharField(max_length=100)
    expires_at = models.DateTimeField()

    class Meta:
        db_table = "mzs_delivery_file"
        constraints = [
            models.UniqueConstraint(fields=["delivery", "kind", "attempt"], name="mzs_delivery_file_attempt")
        ]
