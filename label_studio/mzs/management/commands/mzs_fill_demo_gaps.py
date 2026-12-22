"""Fill the approved 8082 demo data gaps without adopting existing demo data."""

import json
import logging
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from mzs.demo_gap_builder import APPROVED_ORGANIZATION_ID, DemoGapBuilder
from mzs.demo_gap_lock import (
    GapLockTimeout,
    acquire_pg_transaction_lock,
    gap_advisory_key,
    gap_fill_lock,
)
from mzs.demo_gap_manifest import (
    GapFillManifest,
    database_instance_identity,
    probe_manifest_commit,
    reconcile_manifests,
    record_run_marker,
)
from mzs.demo_models import DemoGapLedger
from mzs.delivery.storage import root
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
        instance = database_instance_identity(connection)
        return {
            'database_name': str(live_name),
            'database_vendor': connection.vendor,
            'database_host': instance.get('host', ''),
            'database_port': instance.get('port'),
            'database_instance': instance,
        }

    def _organization(self, options):
        try:
            org = Organization.objects.select_for_update().get(pk=options['organization'])
        except Organization.DoesNotExist as exc:
            raise CommandError('The demo organization does not exist.') from exc
        if org.pk != APPROVED_ORGANIZATION_ID:
            raise CommandError(
                f'Gap-fill is only approved for organization {APPROVED_ORGANIZATION_ID}; '
                f'refusing organization {org.pk} before any write.'
            )
        return org

    def _lock_timeout(self):
        return getattr(settings, 'MZS_DEMO_GAP_LOCK_TIMEOUT_SECONDS', 5)

    def handle(self, *args, **options):
        if not transaction.get_autocommit():
            raise CommandError('Demo gap fill requires database autocommit.')
        target = self.verify_target(options)
        timeout = self._lock_timeout()
        root_path = root()

        try:
            with gap_fill_lock(root_path, timeout=timeout):
                if options['reconcile']:
                    with transaction.atomic(durable=True):
                        org = self._organization(options)
                        if connection.vendor == 'postgresql':
                            acquire_pg_transaction_lock(
                                connection,
                                gap_advisory_key(target['database_instance'], org.pk),
                                timeout=timeout,
                            )
                        reconciled = reconcile_manifests(
                            organization_id=org.pk,
                            database_name=target['database_name'],
                            database_vendor=target['database_vendor'],
                            database_instance=target['database_instance'],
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
                body_completed = False
                interrupted = False
                failure = None
                probe_state = None
                caught = None
                result = None
                result_warnings = []
                try:
                    with transaction.atomic(durable=True):
                        org = self._organization(options)
                        if connection.vendor == 'postgresql':
                            acquire_pg_transaction_lock(
                                connection,
                                gap_advisory_key(target['database_instance'], org.pk),
                                timeout=timeout,
                            )
                        ledger, ledger_is_new = DemoGapLedger.objects.get_or_create(organization=org)
                        reconciled = reconcile_manifests(
                            organization_id=org.pk,
                            database_name=target['database_name'],
                            database_vendor=target['database_vendor'],
                            database_instance=target['database_instance'],
                        )
                        manifest = GapFillManifest.start(
                            organization_id=org.pk,
                            database_name=target['database_name'],
                            database_vendor=target['database_vendor'],
                            database_host=target['database_host'],
                            database_port=target['database_port'],
                            database_instance=target['database_instance'],
                        )

                        def mark_committed():
                            nonlocal committed
                            committed = True
                            manifest.mark_committed()

                        transaction.on_commit(mark_committed)
                        result = DemoGapBuilder(
                            org, manifest, ledger=ledger, ledger_is_new=ledger_is_new
                        ).build()
                        record_run_marker(
                            org.pk,
                            manifest.data['run_id'],
                            manifest_path=manifest.path,
                        )
                        result['database'] = 'default'
                        result['reconciled_manifests'] = reconciled
                        body_completed = True
                except BaseException as exc:
                    caught = exc
                    failure = exc
                    interrupted = isinstance(exc, (KeyboardInterrupt, SystemExit))
                finally:
                    if manifest is not None:
                        if committed:
                            try:
                                manifest.remove()
                            except Exception as exc:
                                result_warnings.append(f'Could not remove committed manifest: {exc}')
                                logger.exception(
                                    'Could not remove committed gap-fill manifest %s', manifest.path
                                )
                        elif body_completed:
                            # The transaction body finished; the exception happened while
                            # committing or receiving the commit receipt. Probe under the
                            # shared lock and use the persistent run marker.
                            probe_state = probe_manifest_commit(
                                manifest, target['database_instance'], timeout=timeout
                            )
                            if probe_state == 'committed':
                                try:
                                    manifest.mark_committed()
                                    logger.warning(
                                        'Gap-fill commit succeeded but its receipt failed; '
                                        'manifest %s kept as committed for reconciliation.',
                                        manifest.path,
                                    )
                                except Exception as exc:
                                    result_warnings.append(
                                        f'Could not mark committed manifest: {exc}'
                                    )
                                    logger.exception(
                                        'Could not mark committed gap-fill manifest %s for reconciliation.',
                                        manifest.path,
                                    )
                            elif probe_state == 'rolled_back':
                                try:
                                    manifest.cleanup(keep_manifest=False)
                                except Exception as exc:
                                    result_warnings.append(
                                        f'Could not clean rolled-back artifacts: {exc}'
                                    )
                                    logger.exception(
                                        'Could not clean rolled-back gap-fill artifacts; manifest %s requires reconciliation.',
                                        manifest.path,
                                    )
                            else:
                                try:
                                    manifest.mark_commit_unknown(failure)
                                except Exception as exc:
                                    result_warnings.append(
                                        f'Could not record unknown commit state: {exc}'
                                    )
                                    logger.exception(
                                        'Could not record unknown commit state for manifest %s.',
                                        manifest.path,
                                    )
                                logger.warning(
                                    'Gap-fill commit result is unknown and could not be verified; '
                                    'kept files and manifest %s for explicit reconciliation.',
                                    manifest.path,
                                )
                        elif interrupted:
                            try:
                                manifest.cleanup(keep_manifest=True)
                            except Exception as exc:
                                result_warnings.append(
                                    f'Could not clean interrupted artifacts: {exc}'
                                )
                                logger.exception(
                                    'Could not clean interrupted gap-fill artifacts; manifest %s requires reconciliation.',
                                    manifest.path,
                                )
                        else:
                            try:
                                manifest.cleanup(keep_manifest=False)
                            except Exception as exc:
                                result_warnings.append(
                                    f'Could not clean rolled-back artifacts: {exc}'
                                )
                                logger.exception(
                                    'Could not clean rolled-back gap-fill artifacts; manifest %s requires reconciliation.',
                                    manifest.path,
                                )
                    if caught is not None and (committed or probe_state == 'committed'):
                        message = (
                            'Gap-fill transaction committed but its receipt/manifest step failed; '
                            'returning the committed result. Error: %s'
                        )
                        logger.warning(message, caught)
                        result_warnings.append(message % caught)
                        caught = None
                if caught is not None:
                    raise caught
                if result is not None and result_warnings:
                    result.setdefault('warnings', []).extend(result_warnings)
                self.stdout.write(json.dumps(result, ensure_ascii=False, indent=2))
        except GapLockTimeout as exc:
            raise CommandError(str(exc)) from exc
