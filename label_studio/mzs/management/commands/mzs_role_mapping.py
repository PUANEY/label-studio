import json

from django.core.management.base import BaseCommand
from organizations.models import OrganizationMember
from projects.models import Project


class Command(BaseCommand):
    help = 'Report proposed W0 member role mappings. This command only reads data.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Explicitly request the default read-only report.')
        parser.add_argument('--organization-id', type=int)

    def handle(self, *args, **options):
        members = OrganizationMember.objects.select_related('organization', 'user', 'mzs_access').order_by(
            'organization_id', 'pk'
        )
        if options['organization_id'] is not None:
            members = members.filter(organization_id=options['organization_id'])
        creators = set(Project.objects.values_list('organization_id', 'created_by_id').distinct())
        for member in members.iterator():
            if (
                member.deleted_at
                or not member.user.is_active
                or not member.user.email
                or (hasattr(member, 'mzs_access') and not member.mzs_access.enabled)
            ):
                basis, role = 'unmapped', 'no_role'
            elif member.is_owner:
                basis, role = 'organization_admin', 'admin'
            elif (member.organization_id, member.user_id) in creators:
                basis, role = 'project_creator_or_manager', 'manager'
            else:
                basis, role = 'other_member', 'annotator'
            self.stdout.write(
                json.dumps(
                    dict(
                        organization_id=member.organization_id,
                        member_id=member.pk,
                        user_id=member.user_id,
                        email=member.user.email,
                        basis=basis,
                        proposed_role=role,
                    ),
                    ensure_ascii=False,
                )
            )
