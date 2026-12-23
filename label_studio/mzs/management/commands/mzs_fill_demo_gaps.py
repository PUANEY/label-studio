"""Fill the approved 8082 demo data gaps without adopting existing demo data."""

import json
import logging
import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection, transaction
from mzs.demo_gap_builder import APPROVED_ORGANIZATION_ID, DemoGapBuilder
from mzs.demo_gap_lock import (
    GapLockTimeout,
    acquire_pg_transaction_lock,
    gap_advisory_key,
    gap_fill_lock,
)
from mzs.demo_gap_manifest import (
    GapFillManifest,
    archive_legacy_manifests,
    cleanup_root_owner_if_unowned,
    database_instance_identity,
    discard_manifest,
    ensure_db_root_owner,
    instance_reconcile_ready,
    mark_root_owner_committed,
    mark_root_owner_prepared,
    migrate_legacy_pg_root_owner,
    read_root_owner,
    restore_root_owner,
    probe_manifest_commit,
    reconcile_manifests,
    record_run_marker,
    refresh_connection_identity,
    validate_root_ownership,
    write_root_owner,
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
        parser.add_argument(
            '--archive-legacy-manifests',
            action='store_true',
            help=(
                'Archive verified legacy PG manifests that lack recovery-generation/OID '
                'evidence without deleting any artifacts.'
            ),
        )
        parser.add_argument(
            '--discard-manifest',
            metavar='RUN_ID',
            help=(
                'Controlled recovery: discard one manifest and its artifacts only when '
                'no persistent commit evidence exists.'
            ),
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

    def _organization(self, options, *, deadline=None):
        if connection.vendor == 'postgresql' and deadline is not None:
            remaining = max(0.001, deadline - time.monotonic())
            with connection.cursor() as cursor:
                cursor.execute('SET LOCAL lock_timeout = %s', [f'{max(1, int(remaining * 1000))}ms'])
        try:
            org = Organization.objects.select_for_update().get(pk=options['organization'])
        except Organization.DoesNotExist as exc:
            raise CommandError('The demo organization does not exist.') from exc
        except DatabaseError as exc:
            message = str(exc).lower()
            if connection.vendor == 'postgresql' and (
                'lock timeout' in message or 'canceling statement due to lock timeout' in message
            ):
                raise GapLockTimeout(
                    'Could not acquire gap-fill organization row lock within the configured timeout.'
                ) from exc
            raise
        if org.pk != APPROVED_ORGANIZATION_ID:
            raise CommandError(
                f'Gap-fill is only approved for organization {APPROVED_ORGANIZATION_ID}; '
                f'refusing organization {org.pk} before any write.'
            )
        return org

    def _lock_timeout(self):
        return getattr(settings, 'MZS_DEMO_GAP_LOCK_TIMEOUT_SECONDS', 5)

    @staticmethod
    def _remaining(deadline):
        return max(0.001, deadline - time.monotonic())

    def handle(self, *args, **options):
        if not transaction.get_autocommit():
            raise CommandError('Demo gap fill requires database autocommit.')
        timeout = self._lock_timeout()
        deadline = time.monotonic() + timeout
        root_path = root()

        try:
            with gap_fill_lock(root_path, timeout=timeout):
                remaining = self._remaining(deadline)
                identity, refresh_error = refresh_connection_identity(connection)
                if identity is None:
                    raise CommandError(
                        f'Gap-fill refused: could not open a verified database connection: {refresh_error}'
                    )
                target = self.verify_target(options)
                target['database_instance'] = identity
                organization = None
                if options.get('archive_legacy_manifests') or options.get('discard_manifest'):
                    organization = Organization.objects.filter(pk=options['organization']).first()
                    if organization is None:
                        raise CommandError('The demo organization does not exist.')
                    if organization.pk != APPROVED_ORGANIZATION_ID:
                        raise CommandError(
                            f'Gap-fill is only approved for organization {APPROVED_ORGANIZATION_ID}; '
                            f'refusing organization {organization.pk} before any write.'
                        )
                    if options.get('archive_legacy_manifests'):
                        archive_result = archive_legacy_manifests(
                            organization.pk,
                            identity,
                            timeout=self._remaining(deadline),
                        )
                        if not options.get('reconcile'):
                            self.stdout.write(
                                json.dumps(
                                    {
                                        'archived_legacy': archive_result,
                                        'organization': organization.pk,
                                        'database': 'default',
                                    },
                                    ensure_ascii=False,
                                    indent=2,
                                )
                            )
                            return
                    if options.get('discard_manifest'):
                        discard_result = discard_manifest(
                            organization.pk,
                            options['discard_manifest'],
                            database_instance=identity,
                            timeout=self._remaining(deadline),
                        )
                        if not discard_result.get('discarded'):
                            raise CommandError(
                                'Gap-fill refused to discard manifest: '
                                + '; '.join(discard_result.get('warnings') or ['unknown reason'])
                            )
                        if not options.get('reconcile'):
                            self.stdout.write(
                                json.dumps(
                                    {
                                        'discarded': discard_result,
                                        'organization': organization.pk,
                                        'database': 'default',
                                    },
                                    ensure_ascii=False,
                                    indent=2,
                                )
                            )
                            return
                if options['reconcile']:
                    if organization is None:
                        organization = Organization.objects.filter(pk=options['organization']).first()
                        if organization is None:
                            raise CommandError('The demo organization does not exist.')
                        if organization.pk != APPROVED_ORGANIZATION_ID:
                            raise CommandError(
                                f'Gap-fill is only approved for organization {APPROVED_ORGANIZATION_ID}; '
                                f'refusing organization {organization.pk} before any write.'
                            )
                    org = organization
                    extra_warnings = []
                    if refresh_error:
                        extra_warnings.append(refresh_error)
                    if not instance_reconcile_ready(identity):
                        detail = identity.get('identity_error') if isinstance(identity, dict) else None
                        extra_warnings.append(
                            'Database instance identity is incomplete or points at a recovery '
                            f'replica; keeping all gap-fill artifacts. {detail or ""}'.strip()
                        )
                        reconciled = reconcile_manifests(
                            organization_id=org.pk,
                            database_name=target['database_name'],
                            database_vendor=target['database_vendor'],
                            database_instance=target['database_instance'],
                            timeout=self._remaining(deadline),
                            connection_refreshed=True,
                            extra_warnings=extra_warnings,
                            read_only=True,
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
                    with transaction.atomic(durable=True):
                        remaining = self._remaining(deadline)
                        org = self._organization(options, deadline=deadline)
                        remaining = self._remaining(deadline)
                        if connection.vendor == 'postgresql':
                            acquire_pg_transaction_lock(
                                connection,
                                gap_advisory_key(target['database_instance'], org.pk),
                                timeout=remaining,
                            )
                        remaining = self._remaining(deadline)
                        reconciled = reconcile_manifests(
                            organization_id=org.pk,
                            database_name=target['database_name'],
                            database_vendor=target['database_vendor'],
                            database_instance=target['database_instance'],
                            timeout=remaining,
                            connection_refreshed=True,
                            extra_warnings=extra_warnings,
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

                if refresh_error:
                    raise CommandError(f'Gap-fill refused: {refresh_error}')
                if not instance_reconcile_ready(identity):
                    detail = identity.get('identity_error') or 'missing writer/recovery generation evidence'
                    raise CommandError(
                        'Gap-fill refused: could not verify the writer database instance '
                        f'identity ({detail}); refusing to write.'
                    )

                manifest = None
                committed = False
                body_completed = False
                interrupted = False
                failure = None
                probe_state = None
                caught = None
                result = None
                result_warnings = []
                root_marker_touched = False
                previous_root_owner = None
                try:
                    with transaction.atomic(durable=True):
                        remaining = self._remaining(deadline)
                        org = self._organization(options, deadline=deadline)
                        remaining = self._remaining(deadline)
                        if connection.vendor == 'postgresql':
                            acquire_pg_transaction_lock(
                                connection,
                                gap_advisory_key(target['database_instance'], org.pk),
                                timeout=remaining,
                            )
                        remaining = self._remaining(deadline)
                        ledger, ledger_is_new = DemoGapLedger.objects.get_or_create(organization=org)
                        reconciled = reconcile_manifests(
                            organization_id=org.pk,
                            database_name=target['database_name'],
                            database_vendor=target['database_vendor'],
                            database_instance=target['database_instance'],
                            timeout=remaining,
                            connection_refreshed=True,
                        )
                        if reconciled.get('warnings'):
                            raise CommandError(
                                'Gap-fill refused: existing gap-fill manifests require attention '
                                'before writing: ' + '; '.join(reconciled['warnings'])
                            )
                        try:
                            if migrate_legacy_pg_root_owner(
                                org.pk, root_path, target['database_instance']
                            ):
                                result_warnings.append(
                                    'Migrated legacy R5 PostgreSQL delivery-root owner markers to the current '
                                    'database OID/recovery generation while preserving root generation.'
                                )
                        except Exception as exc:
                            result_warnings.append(
                                f'Could not migrate legacy PostgreSQL delivery-root owner markers: {exc}.'
                            )
                        ownership = validate_root_ownership(
                            org.pk, root_path, target['database_instance'], for_write=True
                        )
                        if not ownership['ok']:
                            raise CommandError(
                                'Gap-fill refused: delivery root ownership could not be verified: '
                                + str(ownership.get('reason') or 'unknown evidence.')
                            )
                        root_generation = ownership['generation']
                        previous_root_owner = read_root_owner(root_path)
                        if ownership.get('write_root_marker'):
                            write_root_owner(
                                root_path,
                                identity=target['database_instance'],
                                generation=root_generation,
                            )
                            root_marker_touched = True
                        elif previous_root_owner is None or previous_root_owner.get('transaction_state') != 'committed':
                            # A new first run on an existing prepared/rolled-back
                            # root needs a fresh prepared state, but a committed
                            # root must never be downgraded by a later run.
                            mark_root_owner_prepared(root_path)
                            root_marker_touched = True
                        ensure_db_root_owner(
                            org.pk, target['database_instance'], root_generation
                        )
                        manifest = GapFillManifest.start(
                            organization_id=org.pk,
                            database_name=target['database_name'],
                            database_vendor=target['database_vendor'],
                            database_host=target['database_host'],
                            database_port=target['database_port'],
                            database_instance=target['database_instance'],
                            root_generation=root_generation,
                        )

                        def mark_committed():
                            nonlocal committed
                            committed = True
                            try:
                                mark_root_owner_committed(root_path)
                            except Exception:
                                logger.exception(
                                    'Could not mark delivery-root owner marker committed.'
                                )
                            manifest.mark_committed()

                        transaction.on_commit(mark_committed)
                        result = DemoGapBuilder(
                            org, manifest, ledger=ledger, ledger_is_new=ledger_is_new
                        ).build()
                        record_run_marker(
                            org.pk,
                            manifest.data['run_id'],
                            manifest_path=manifest.path,
                            root_generation=root_generation,
                        )
                        # Persist the per-run phase before leaving the transaction
                        # so a hard exit before COMMIT is distinguishable from an
                        # in-doubt commit attempt.
                        manifest.mark_commit_prepared()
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
                                mark_root_owner_committed(root_path)
                                manifest.remove()
                            except Exception as exc:
                                result_warnings.append(f'Could not remove committed manifest: {exc}')
                                logger.exception(
                                    'Could not remove committed gap-fill manifest %s', manifest.path
                                )
                        elif body_completed or manifest.data.get('phase') == 'commit_prepared':
                            # The transaction body finished or the persistent commit
                            # phase was written before the failure. Keep the prepared
                            # root marker until the probe proves commit or rollback.
                            probe_state = probe_manifest_commit(
                                manifest, target['database_instance'], timeout=self._remaining(deadline)
                            )
                            if probe_state == 'committed':
                                try:
                                    # The probe restored the committed disk owner marker
                                    # under the lock before returning committed.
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
                                    restore_root_owner(root_path, previous_root_owner)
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
                                    # Do not remove the prepared root marker: rollback is
                                    # not proven. A later reconcile can confirm commit and
                                    # restore the committed marker, or an operator can use
                                    # the controlled discard path after verification.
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
                                    'kept files, prepared root marker and manifest %s for explicit reconciliation.',
                                    manifest.path,
                                )
                        elif interrupted:
                            try:
                                restore_root_owner(root_path, previous_root_owner)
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
                                restore_root_owner(root_path, previous_root_owner)
                                manifest.cleanup(keep_manifest=False)
                            except Exception as exc:
                                result_warnings.append(
                                    f'Could not clean rolled-back artifacts: {exc}'
                                )
                                logger.exception(
                                    'Could not clean rolled-back gap-fill artifacts; manifest %s requires reconciliation.',
                                    manifest.path,
                                )
                    elif root_marker_touched and not committed and probe_state != 'committed':
                        # Failure occurred after touching the root marker but before a
                        # manifest existed; restore prior ownership evidence.
                        restore_root_owner(root_path, previous_root_owner)
                        cleanup_root_owner_if_unowned(
                            root_path,
                            org.pk,
                            identity=target['database_instance'],
                            generation=root_generation,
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
