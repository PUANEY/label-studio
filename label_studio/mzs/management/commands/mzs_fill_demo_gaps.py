"""Fill the approved 8082 demo data gaps without adopting existing demo data."""

import json
import logging
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from mzs.demo_gap_builder import DemoGapBuilder
from mzs.demo_gap_manifest import GapFillManifest, reconcile_manifests
from mzs.demo_models import DemoGapLedger
from organizations.models import Organization

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Add the four approved demo projects, reviewer role, timeline corrections and real deliveries.'
    requires_migrations_checks = True

    def add_arguments(self, parser):
        parser.add_argument('--organization', required=True, type=int, help='Existing organization ID.')
        parser.add_argument(
            '--database',
            default='default',
            help='Only the default database connection is supported; other aliases are refused.',
        )
        parser.add_argument(
            '--expect-database', required=True, help='Expected SQLite path or PostgreSQL database name.'
        )
        parser.add_argument(
            '--expect-database-host', help='Required for PostgreSQL; expected host or socket directory.'
        )
        parser.add_argument('--expect-database-port', type=int, help='Required for PostgreSQL; expected port.')
        parser.add_argument('--expect-delivery-root', required=True, help='Expected private artifact directory.')
        parser.add_argument(
            '--reconcile',
            action='store_true',
            help='Clean interrupted gap-fill manifests for this database and exit.',
        )

    def verify_target(self, options):
        db = options.get('database') or 'default'
        if db != 'default':
            raise CommandError(
                f'Gap-fill only supports the default database connection; refusing alias {db!r} before any write.'
            )
        live_name = str(connection.settings_dict['NAME'])
        expected = options['expect_database']
        if connection.vendor == 'sqlite' and live_name != ':memory:' and not live_name.startswith('file:'):
            live_name, expected = Path(live_name).resolve(), Path(expected).resolve()
            if not live_name.is_file():
                raise CommandError(f'The configured SQLite database does not exist: {live_name}')
        if connection.vendor not in ('sqlite', 'postgresql'):
            raise CommandError('Demo gap fill supports only SQLite and PostgreSQL.')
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
        return {
            'database_name': str(live_name),
            'database_vendor': connection.vendor,
            'database_host': str(connection.settings_dict.get('HOST') or ''),
            'database_port': connection.settings_dict.get('PORT'),
        }

    def _organization(self, options):
        try:
            return Organization.objects.select_for_update().get(pk=options['organization'])
        except Organization.DoesNotExist as exc:
            raise CommandError('The demo organization does not exist.') from exc

    def handle(self, *args, **options):
        if not transaction.get_autocommit():
            raise CommandError('Demo gap fill requires database autocommit.')
        target = self.verify_target(options)

        if options['reconcile']:
            with transaction.atomic(durable=True):
                org = self._organization(options)
                reconciled = reconcile_manifests(
                    organization_id=org.pk,
                    database_name=target['database_name'],
                    database_vendor=target['database_vendor'],
                )
            self.stdout.write(
                json.dumps(
                    {
                        'reconciled': reconciled,
                        'organization': org.pk,
                        'database': 'default',
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return

        manifest = None
        committed = False
        interrupted = False
        result = None
        try:
            with transaction.atomic(durable=True):
                org = self._organization(options)
                ledger, ledger_is_new = DemoGapLedger.objects.get_or_create(organization=org)
                reconciled = reconcile_manifests(
                    organization_id=org.pk,
                    database_name=target['database_name'],
                    database_vendor=target['database_vendor'],
                )
                manifest = GapFillManifest.start(
                    organization_id=org.pk,
                    database_name=target['database_name'],
                    database_vendor=target['database_vendor'],
                    database_host=target['database_host'],
                    database_port=target['database_port'],
                )

                def mark_committed():
                    nonlocal committed
                    committed = True
                    manifest.mark_committed()

                transaction.on_commit(mark_committed)
                result = DemoGapBuilder(
                    org, manifest, ledger=ledger, ledger_is_new=ledger_is_new
                ).build()
                result['database'] = 'default'
                result['reconciled_manifests'] = reconciled
        except BaseException as exc:
            interrupted = isinstance(exc, (KeyboardInterrupt, SystemExit))
            raise
        finally:
            if manifest is not None:
                if committed:
                    try:
                        manifest.remove()
                    except Exception:
                        logger.exception('Could not remove committed gap-fill manifest %s', manifest.path)
                else:
                    try:
                        manifest.cleanup(keep_manifest=interrupted)
                    except Exception:
                        logger.exception(
                            'Could not clean gap-fill artifacts; manifest %s requires reconciliation.',
                            manifest.path,
                        )
        self.stdout.write(json.dumps(result, ensure_ascii=False, indent=2))
