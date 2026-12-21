"""Periodic model connectivity checks.

Health checks are deliberately outside the business Job bus: they never appear in the task panel.
This command reuses the same ``mzs_model_check`` queue the API writes to, so an operator can run it
from cron or a systemd timer.

    python manage.py mzs_check_models [--organization <id>] [--include-disabled]
"""

from contextlib import suppress
from signal import SIGINT, SIGTERM, signal
from threading import Event

from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, close_old_connections
from mzs.model_registry.models import ModelEndpoint
from mzs.model_registry.services import run_check


class Command(BaseCommand):
    help = 'Run connectivity checks for registered model endpoints.'

    def add_arguments(self, parser):
        parser.add_argument('--organization', type=int, default=None)
        parser.add_argument('--include-disabled', action='store_true')
        parser.add_argument('--interval', type=int, default=0, help='Seconds between sweeps (0 runs once).')

    def handle(self, *args, **options):
        interval = options['interval']
        if interval == 0:
            return self.check_models(options)
        if interval < 60 or options['include_disabled']:
            raise CommandError('Scheduled checks require at least 60 seconds and enabled endpoints only.')
        stopped = Event()
        previous = {sig: signal(sig, lambda *_: stopped.set()) for sig in (SIGTERM, SIGINT)}
        try:
            while not stopped.is_set():
                close_old_connections()
                with suppress(OperationalError):
                    self.check_models(options, stopped=stopped)
                stopped.wait(interval)
        finally:
            for sig, handler in previous.items():
                signal(sig, handler)

    def check_models(self, options, *, stopped=None):
        endpoints = ModelEndpoint.objects.all()
        if options['organization'] is not None:
            endpoints = endpoints.filter(organization_id=options['organization'])
        if not options['include_disabled']:
            endpoints = endpoints.filter(enabled=True)
        checked = failed = 0
        for endpoint_id in endpoints.order_by('pk').values_list('pk', flat=True).iterator():
            if stopped is not None and stopped.is_set():
                break
            check = run_check(endpoint_id)
            if check is None:
                continue
            checked += 1
            if check.status != 'succeeded':
                failed += 1
                # Sanitized diagnostics only: no address, no credential, no response body.
                self.stderr.write(f'model {endpoint_id}: {check.message or check.status}')
        self.stdout.write(f'checked={checked} failed={failed}')
