import logging
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone
from mzs.demo_artifacts import remove_artifacts, verify_artifacts
from mzs.demo_builder import DemoBuilder
from mzs.demo_models import DemoSeed
from mzs.demo_ownership import Ownership, check_deliveries, delete_owned, verify_claims, verify_reset_scope
from organizations.models import Organization

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Seed a fictional MZS demo in an existing organization; never use on a production tenant.'
    requires_migrations_checks = True

    def add_arguments(self, parser):
        parser.add_argument('--organization', required=True, type=int, help='Existing organization ID.')
        parser.add_argument(
            '--expect-database', required=True, help='Expected SQLite path or PostgreSQL database name.'
        )
        parser.add_argument(
            '--expect-database-host', help='Required for PostgreSQL; expected host or socket directory.'
        )
        parser.add_argument('--expect-database-port', type=int, help='Required for PostgreSQL; expected port.')
        parser.add_argument('--expect-delivery-root', required=True, help='Expected private artifact directory.')
        parser.add_argument('--reset', action='store_true', help='Remove only owned demo records and rebuild them.')

    def verify_target(self, options):
        live_name = str(connection.settings_dict['NAME'])
        expected = options['expect_database']
        if connection.vendor == 'sqlite' and live_name != ':memory:' and not live_name.startswith('file:'):
            live_name, expected = Path(live_name).resolve(), Path(expected).resolve()
            if not live_name.is_file():
                raise CommandError(f'The configured SQLite database does not exist: {live_name}')
        if connection.vendor not in ('sqlite', 'postgresql'):
            raise CommandError('Demo seeding supports only SQLite and PostgreSQL.')
        if live_name != expected:
            raise CommandError(f'Database target mismatch: configured {live_name}, expected {expected}.')
        if connection.vendor == 'postgresql':
            expected_host = options['expect_database_host']
            expected_port = options['expect_database_port']
            if not expected_host or not expected_port:
                raise CommandError('PostgreSQL requires --expect-database-host and --expect-database-port.')
            connection.ensure_connection()
            actual = connection.connection.info
            if (actual.dbname, actual.host, int(actual.port)) != (expected, expected_host, expected_port):
                raise CommandError('PostgreSQL database host, port or name mismatch.')
        actual_root = Path(settings.MZS_DELIVERY_ROOT).resolve()
        if actual_root != Path(options['expect_delivery_root']).resolve():
            raise CommandError(f'Delivery root mismatch: configured {actual_root}.')

    def handle(self, *args, **options):
        if not transaction.get_autocommit():
            raise CommandError('Demo seeding requires database autocommit.')
        self.verify_target(options)
        owned = Ownership()
        old_keys = {}
        committed = False
        changed = False

        def mark_committed():
            nonlocal committed
            committed = True

        try:
            with transaction.atomic(durable=True):
                transaction.on_commit(mark_committed)
                try:
                    org = Organization.objects.select_for_update().get(pk=options['organization'])
                except Organization.DoesNotExist as exc:
                    raise CommandError('The demo organization does not exist.') from exc
                ledger, new = DemoSeed.objects.get_or_create(organization=org)
                if not new:
                    # SQLite has no row locks. Reserve the writer lock before scanning relationships.
                    if connection.vendor == 'sqlite':
                        DemoSeed.objects.filter(pk=ledger.pk).update(counts=ledger.counts)
                    if not options['reset']:
                        verify_claims(ledger, reset=False)
                        check_deliveries(ledger.rows, timezone.now())
                        verify_artifacts(ledger.artifact_keys, ledger.rows, reset=False)
                        self.report('unchanged', org.pk, ledger.counts)
                        return
                    verify_reset_scope(ledger)
                    verify_artifacts(ledger.artifact_keys, ledger.rows, reset=True)
                    delete_owned(ledger.rows)
                    if ledger.claims.exists():
                        raise CommandError('Reset refused: some owned rows could not be removed.')
                    old_keys = ledger.artifact_keys
                ledger.counts = DemoBuilder(org, owned).build()
                owned.claim_rows(ledger)
                ledger.rows = owned.rows
                ledger.artifact_keys = owned.artifact_keys
                ledger.save(update_fields=['counts', 'rows', 'artifact_keys'])
                changed = True
        finally:
            if not committed:
                self.clean_files(owned.artifact_keys)
            elif changed:
                try:
                    self.clean_files(old_keys)
                finally:
                    cache.delete_many([f'mzs:overview:storage:{org.pk}:{scope}' for scope in (0, 1)])
        self.report('created' if new else 'reset', org.pk, ledger.counts)

    def clean_files(self, keys):
        try:
            remove_artifacts(keys)
        except (OSError, ValueError):
            logger.exception('Could not remove demo files; review the private delivery directory manually.')

    def report(self, operation, org_id, counts):
        self.stdout.write(
            f'organization={org_id} {operation}: ' + ' '.join(f'{key}={value}' for key, value in counts.items())
        )
