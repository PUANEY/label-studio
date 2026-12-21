from django.conf import settings
from django.db import models


class OrganizationAccess(models.Model):
    organization = models.OneToOneField('organizations.Organization', on_delete=models.CASCADE)
    version = models.PositiveBigIntegerField(default=1)


class Role(models.Model):
    organization = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE)
    key = models.CharField(max_length=80)
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    enabled = models.BooleanField(default=True)
    system = models.BooleanField(default=False)
    permission_codes = models.JSONField(default=list)
    version = models.PositiveBigIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'mzs'
        constraints = [models.UniqueConstraint(fields=['organization', 'key'], name='mzs_org_role_key')]


class MemberAccess(models.Model):
    member = models.OneToOneField(
        'organizations.OrganizationMember', on_delete=models.CASCADE, related_name='mzs_access'
    )
    enabled = models.BooleanField(default=True)
    display_name = models.CharField(max_length=150, blank=True)
    roles = models.ManyToManyField(Role, related_name='member_accesses', blank=True)
    version = models.PositiveBigIntegerField(default=1)


class Menu(models.Model):
    organization = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE)
    parent = models.ForeignKey('self', on_delete=models.RESTRICT, null=True, related_name='children')
    type = models.CharField(max_length=12)
    key = models.CharField(max_length=80)
    title_zh = models.CharField(max_length=150)
    title_en = models.CharField(max_length=150)
    route_key = models.CharField(max_length=40, null=True)
    permission = models.CharField(max_length=80, null=True)
    order = models.IntegerField()
    enabled = models.BooleanField(default=True)
    system = models.BooleanField(default=False)
    version = models.PositiveBigIntegerField(default=1)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['organization', 'key'], name='mzs_org_menu_key')]


class Preferences(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    theme = models.CharField(max_length=8, default='system')
    locale = models.CharField(max_length=5, default='zh-CN')


class AccessAudit(models.Model):
    organization = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    action = models.CharField(max_length=120)
    object_id = models.PositiveBigIntegerField()
    before = models.JSONField(null=True)
    after = models.JSONField(null=True)
    access_version = models.PositiveBigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)


class AccessReplay(models.Model):
    organization = models.ForeignKey('organizations.Organization', on_delete=models.CASCADE)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    action = models.CharField(max_length=160)
    key = models.CharField(max_length=255)
    body = models.JSONField()
    response = models.JSONField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['organization', 'actor', 'action', 'key'], name='mzs_replay_key')
        ]
