"""Create the first organization and its initial administrator on an empty production database.

The command is intentionally one-shot: it refuses to run when any user or organization already
exists, so it can never promote an existing account or silently grant roles during an upgrade.
The password is read from standard input and is never accepted on the command line.
"""

import json
import sys

from django.contrib.auth import get_user_model, password_validation
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from mzs.access.models import MemberAccess, Role
from mzs.access.services import seed_organization
from organizations.models import Organization, OrganizationMember


class Command(BaseCommand):
    help = 'Create the first organization and administrator using a password from standard input.'

    def add_arguments(self, parser):
        parser.add_argument('--email', required=True)
        parser.add_argument('--organization-title', default='迈智数')

    def handle(self, *args, **options):
        email = (options['email'] or '').strip().lower()
        title = (options['organization_title'] or '').strip()
        if not email or '@' not in email:
            raise CommandError('A valid administrator email is required.')
        if not title:
            raise CommandError('An organization title is required.')
        if sys.stdin.isatty():
            raise CommandError('Pipe the administrator password through standard input.')
        password = sys.stdin.readline().rstrip('\r\n')
        if not password:
            raise CommandError('An administrator password is required on standard input.')

        User = get_user_model()
        with transaction.atomic():
            # Serialize two concurrent bootstraps by locking nothing existing: the emptiness
            # checks plus the unique email/organization rows are the guard. Re-check inside the
            # transaction before creating anything.
            if User.objects.exists() or Organization.objects.exists():
                raise CommandError('Bootstrap requires an empty user and organization dataset.')
            try:
                password_validation.validate_password(password)
            except ValidationError as exc:
                raise CommandError('Password rejected: ' + ' '.join(exc.messages)) from None
            org = Organization.objects.create(title=title)
            seed_organization(org.pk)
            user = User.objects.create_user(email=email, password=password, active_organization=org)
            member, _ = OrganizationMember.objects.get_or_create(user=user, organization=org)
            access, _ = MemberAccess.objects.get_or_create(member=member)
            admin = Role.objects.get(organization=org, key='admin')
            access.roles.add(admin)
        self.stdout.write(
            json.dumps(
                {
                    'organization_id': org.pk,
                    'organization_title': org.title,
                    'user_id': user.pk,
                    'email': user.email,
                    'role': admin.key,
                },
                ensure_ascii=False,
            )
        )
