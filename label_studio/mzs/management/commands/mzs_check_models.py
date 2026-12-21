"""Periodic model connectivity checks.

Health checks are deliberately outside the business Job bus: they never appear in the task panel.
This command reuses the same ``mzs_model_check`` queue the API writes to, so an operator can run it
from cron or a systemd timer.

    python manage.py mzs_check_models [--organization <id>] [--include-disabled]
"""

from django.core.management.base import BaseCommand
from mzs.model_registry.models import ModelEndpoint
from mzs.model_registry.services import run_check


class Command(BaseCommand):
    help = 'Run connectivity checks for registered model endpoints.'

    def add_arguments(self, parser):
        parser.add_argument('--organization', type=int, default=None)
        parser.add_argument('--include-disabled', action='store_true')

    def handle(self, *args, **options):
        endpoints = ModelEndpoint.objects.all()
        if options['organization'] is not None:
            endpoints = endpoints.filter(organization_id=options['organization'])
        if not options['include_disabled']:
            endpoints = endpoints.filter(enabled=True)
        checked = failed = 0
        for endpoint_id in endpoints.order_by('pk').values_list('pk', flat=True).iterator():
            check = run_check(endpoint_id)
            if check is None:
                continue
            checked += 1
            if check.status != 'succeeded':
                failed += 1
                # Sanitized diagnostics only: no address, no credential, no response body.
                self.stderr.write(f'model {endpoint_id}: {check.message or check.status}')
        self.stdout.write(f'checked={checked} failed={failed}')
