import logging
from types import SimpleNamespace

from django.db import migrations, transaction
from django.db.migrations.recorder import MigrationRecorder
from django.utils import timezone

import importlib

m0017 = importlib.import_module('mzs.migrations.0017_menu_directories')

logger = logging.getLogger(__name__)


BUILTIN_MENUS = m0017.BUILTIN_MENUS
BUILTIN_SPECS_BY_KEY = m0017.BUILTIN_SPECS_BY_KEY
LEGACY_0017_DEFAULTS = m0017.LEGACY_0017_DEFAULTS
LEGACY_MODEL_PERMISSION = m0017.LEGACY_MODEL_PERMISSION
MODEL_PERMISSION = m0017.MODEL_PERMISSION
SNAPSHOT_FIELDS = m0017.SNAPSHOT_FIELDS
RESTORABLE_FIELDS = m0017.RESTORABLE_FIELDS
AUTO_JOURNAL_ACTIONS = ('menu.migration_0018_repair', 'menu.migration_0019_repair')
NON_WRITE_ACTIONS = ('menu.migration_review',)
REQUIRED_PRE_EVIDENCE_FIELDS = tuple(SNAPSHOT_FIELDS)


def _as_aware(value):
    if value is None:
        return None
    if timezone.is_naive(value):
        return timezone.make_aware(value, timezone.get_current_timezone())
    return value


def _legacy_0017_applied_at(apps, schema_editor):
    recorder = MigrationRecorder(schema_editor.connection)
    return (
        recorder.migration_qs.filter(app='mzs', name='0017_menu_directories')
        .values_list('applied', flat=True)
        .first()
    )


def _migration_applied_at(schema_editor, name):
    recorder = MigrationRecorder(schema_editor.connection)
    return (
        recorder.migration_qs.filter(app='mzs', name=name)
        .values_list('applied', flat=True)
        .first()
    )


def snapshot_menu(row):
    return m0017.snapshot_menu(row)


def _proposed_row(snapshot):
    row = SimpleNamespace(**snapshot)
    row.pk = snapshot['id']
    return row


def _complete_snapshot(value, *, menu_id=None):
    return m0017._is_valid_menu_snapshot(value, menu_id=menu_id)


def _row_audits(AccessAudit, organization_id, row_id, using):
    return list(
        AccessAudit.objects.using(using)
        .filter(
            organization_id=organization_id,
            object_id=row_id,
            action__startswith='menu.',
        )
        .order_by('created_at', 'pk')
    )


def _has_subsequent_write(audits, cutoff, *, ignore_audit_pks=None):
    cutoff = _as_aware(cutoff)
    if cutoff is None:
        return False
    ignore_audit_pks = set(ignore_audit_pks or ())
    for audit in audits:
        if audit.pk in ignore_audit_pks:
            continue
        if (
            audit.action in NON_WRITE_ACTIONS
            or audit.action in AUTO_JOURNAL_ACTIONS
            or audit.action in m0017.DEFAULT_SEED_ACTIONS
        ):
            continue
        created_at = _as_aware(audit.created_at)
        if created_at is not None and created_at >= cutoff:
            return True
    return False


STRUCTURAL_SNAPSHOT_FIELDS = tuple(
    field for field in SNAPSHOT_FIELDS if field not in ('id', 'permission', 'version')
)


def _trusted_structural_auto_journal_changes(audits, row):
    """Return structural fields changed by a continuous structure-only journal.

    Returns ``None`` when an automatic journal exists but cannot be proven to
    be a continuous chain that only changed structural fields.  A valid chain
    may return an empty set (a same-value journal).
    """
    auto_audits = [audit for audit in audits if audit.action in AUTO_JOURNAL_ACTIONS]
    if not auto_audits:
        return None
    current = snapshot_menu(row)
    changed_fields = set()
    previous_after = None
    for audit in auto_audits:
        before = audit.before if isinstance(audit.before, dict) else None
        after = audit.after if isinstance(audit.after, dict) else None
        if not _complete_snapshot(before, menu_id=row.pk):
            return None
        if not _complete_snapshot(after, menu_id=row.pk):
            return None
        if before.get('permission') != after.get('permission'):
            return None
        for field in STRUCTURAL_SNAPSHOT_FIELDS:
            if before.get(field) != after.get(field):
                changed_fields.add(field)
        if previous_after is not None:
            if any(
                before.get(field) != previous_after.get(field)
                for field in STRUCTURAL_SNAPSHOT_FIELDS
            ):
                return None
        previous_after = after
    if previous_after is None:
        return None
    if any(
        previous_after.get(field) != current.get(field)
        for field in STRUCTURAL_SNAPSHOT_FIELDS
    ):
        return None
    return changed_fields


def _first_auto_journal_before(audits, row):
    for audit in audits:
        if audit.action not in AUTO_JOURNAL_ACTIONS:
            continue
        before = audit.before if isinstance(audit.before, dict) else None
        if not _complete_snapshot(before, menu_id=row.pk):
            return None
        return before
    return None


def _latest_pre_cutoff_evidence(audits, cutoff, *, menu_id=None):
    """Return (evidence, error).  Only complete snapshots count as evidence."""
    cutoff = _as_aware(cutoff)
    if cutoff is None:
        return None, 'reliable 0017 cutoff missing; pending confirmation'
    pre = []
    for audit in audits:
        if audit.action in NON_WRITE_ACTIONS or audit.action in AUTO_JOURNAL_ACTIONS:
            continue
        created_at = _as_aware(audit.created_at)
        if created_at is not None and created_at < cutoff:
            pre.append(audit)
    if not pre:
        return None, None
    latest = pre[-1]
    after = latest.after if isinstance(latest.after, dict) else None
    if not _complete_snapshot(after, menu_id=menu_id):
        return None, 'incomplete pre-0017 audit snapshot; pending confirmation'
    return after, None


def _expected_legacy_0017_state(rows, row, evidence, *, spec=None):
    """Reproduce the exact field shape written by the baseline 0017 migration."""
    key = evidence.get('key')
    if spec is None:
        spec = BUILTIN_SPECS_BY_KEY.get(key)
    if spec is None:
        return None
    parent_id = None
    if spec['parent_key'] is not None:
        candidates = sorted(
            [candidate for candidate in rows if candidate.key == spec['parent_key']],
            key=lambda candidate: candidate.pk,
        )
        if not candidates:
            return None
        parent_id = candidates[0].pk
    if spec['menu_type'] == 'directory':
        expected = {
            'key': key,
            'type': 'directory',
            'title_zh': spec['title_zh'],
            'title_en': spec['title_en'],
            'route_key': None,
            'permission': None,
            'order': spec['order'],
            'enabled': True,
            'system': True,
            'parent_id': parent_id,
        }
        watched = (
            'type', 'parent_id', 'title_zh', 'title_en', 'route_key',
            'permission', 'order', 'enabled', 'system',
        )
    else:
        expected = {
            'key': key,
            'type': 'page',
            'title_zh': evidence.get('title_zh'),
            'title_en': evidence.get('title_en'),
            'route_key': evidence.get('route_key') or spec['route_key'],
            'permission': (
                evidence.get('permission')
                if evidence.get('permission') is not None
                else LEGACY_0017_DEFAULTS[spec['key']]['permission']
            ),
            'order': spec['order'],
            'enabled': evidence.get('enabled'),
            'system': True,
            'parent_id': parent_id,
        }
        watched = (
            'type', 'parent_id', 'order', 'route_key', 'permission', 'system',
        )
    changed = any(evidence.get(field) != expected.get(field) for field in watched)
    expected['version'] = int(evidence.get('version', 0)) + (1 if changed else 0)
    return expected


def _restore_target_from_evidence(evidence):
    return {field: evidence.get(field) for field in RESTORABLE_FIELDS}


def _builtin_spec_for_evidence(evidence, *, rows=None):
    """Resolve a pre-0017 row using the same key/route/title rules as 0017.

    Exact key matches retain the historical restoration path for a
    customer-owned row that uses a built-in key.  For ``system=True`` rows,
    pages fall back to their immutable route and directories fall back to the
    default bilingual title, mirroring ``_resolve_builtin_identities`` so a
    renamed directory is handled the same way as a renamed page.
    """
    key = evidence.get('key')
    spec = BUILTIN_SPECS_BY_KEY.get(key)
    if spec is not None:
        return spec
    if evidence.get('system') is not True:
        return None
    row_type = evidence.get('type')
    if row_type == 'page':
        route_key = evidence.get('route_key')
        route_spec = next(
            (
                item for item in BUILTIN_MENUS
                if item['menu_type'] == 'page' and item['route_key'] == route_key
            ),
            None,
        )
        if route_spec is None:
            return None
        key_spec = BUILTIN_SPECS_BY_KEY.get(key)
        if key_spec is not None and key_spec['key'] != route_spec['key']:
            return None
        return route_spec
    if row_type == 'directory' and not evidence.get('route_key'):
        title_matches = [
            item for item in BUILTIN_MENUS
            if item['menu_type'] == 'directory'
            and item['title_zh'] == evidence.get('title_zh')
            and item['title_en'] == evidence.get('title_en')
        ]
        if len(title_matches) == 1:
            return title_matches[0]
        if rows is not None:
            # Mirror the unique-leftover-directory fallback in
            # ``_resolve_builtin_identities`` using the same resolver, with
            # this row's pre-0017 evidence substituted into its snapshot.
            proposed_rows = []
            replaced = False
            for row in rows:
                snapshot = snapshot_menu(row)
                if snapshot.get('id') == evidence.get('id'):
                    snapshot.update(
                        {field: evidence.get(field) for field in SNAPSHOT_FIELDS}
                    )
                    replaced = True
                proposed_rows.append(_proposed_row(snapshot))
            if not replaced:
                proposed_rows.append(
                    _proposed_row({field: evidence.get(field) for field in SNAPSHOT_FIELDS})
                )
            try:
                mapping = m0017._resolve_builtin_identities(
                    evidence.get('organization_id', 0),
                    proposed_rows,
                    {},
                )
            except m0017.MenuIdentityConflict:
                return None
            for spec_key, mapped_row in mapping.items():
                if mapped_row.pk == evidence.get('id'):
                    resolved = BUILTIN_SPECS_BY_KEY.get(spec_key)
                    if resolved is not None and resolved['menu_type'] == 'directory':
                        return resolved
    return None


def _shape_diff(current, expected):
    fields = (
        'key', 'type', 'title_zh', 'title_en', 'route_key', 'permission',
        'order', 'enabled', 'system', 'parent_id', 'version',
    )
    return {
        field: (current.get(field), expected.get(field))
        for field in fields
        if current.get(field) != expected.get(field)
    }


def _parent_chain_has_cycle(proposed_by_pk, start_pk):
    seen = set()
    current_id = start_pk
    while current_id is not None:
        if current_id in seen:
            return True
        seen.add(current_id)
        current = proposed_by_pk.get(current_id)
        if current is None:
            return False
        current_id = current.get('parent_id')
    return False


def _post_cutoff_non_permission_write(audits, cutoff, r1_at):
    cutoff = _as_aware(cutoff)
    r1_at = _as_aware(r1_at)
    if cutoff is None or r1_at is None:
        return False
    watched = set(m0017.MUTABLE_SNAPSHOT_FIELDS) - {'permission'}
    for audit in audits:
        if (
            audit.action in NON_WRITE_ACTIONS
            or audit.action in AUTO_JOURNAL_ACTIONS
            or audit.action in m0017.DEFAULT_SEED_ACTIONS
        ):
            continue
        created_at = _as_aware(audit.created_at)
        if created_at is None or created_at < cutoff or created_at > r1_at:
            continue
        before = audit.before if isinstance(audit.before, dict) else {}
        after = audit.after if isinstance(audit.after, dict) else {}
        if before and after:
            changed = {
                field for field in set(before) & set(after)
                if before.get(field) != after.get(field)
            }
        elif not before and after:
            changed = set(after)
        else:
            changed = {
                field for field in set(before) | set(after)
                if before.get(field) != after.get(field)
            }
        if changed & watched:
            return True
    return False


def _r1_model_permission_change(
    AccessAudit,
    organization_id,
    row,
    audits,
    *,
    cutoff,
    r1_applied_at,
    using,
):
    """Detect an R1 0018 permission narrowing that bypassed journaling.

    R1 rewrote any matching models.manage row to models.view without a journal.
    Only an explicitly confirmed manage decision with no later authoritative
    write is trusted for restoration; other cases are review-only.
    """
    current = snapshot_menu(row)
    if current.get('type') != 'page' or current.get('route_key') != 'models':
        return None
    if current.get('permission') != MODEL_PERMISSION:
        return None
    if r1_applied_at is None:
        return None
    source_all, permission_all, event_all = m0017._model_permission_source_at(
        AccessAudit, organization_id, row.pk, using, at_time=None
    )
    if event_all is None:
        return None
    is_explicit_manage = (
        source_all == 'explicit'
        and permission_all == LEGACY_MODEL_PERMISSION
    )
    is_default_manage = (
        source_all == 'default_seed'
        and permission_all == LEGACY_MODEL_PERMISSION
    )
    if not is_explicit_manage and not is_default_manage:
        return None
    r1_at = _as_aware(r1_applied_at)
    event_at = _as_aware(event_all.created_at)
    if r1_at is None:
        return None
    if event_at is None:
        logger.warning(
            'R1 menu permission timeline missing event time for org_id=%s row_id=%s; '
            'manual confirmation required',
            organization_id,
            row.pk,
        )
        return (
            'review',
            'model permission event timestamp missing; cannot attribute R1 0018 narrowing; '
            'manual confirmation required',
            None,
        )
    if event_at > r1_at:
        logger.warning(
            'R1 menu permission timeline inversion for organization_id=%s row_id=%s: '
            'latest permission event %s is later than recorded 0018 migration %s; refusing R1 restoration',
            organization_id,
            row.pk,
            event_at,
            r1_at,
        )
        return (
            'review',
            'latest model permission event is later than recorded R1 0018 migration; '
            'cannot attribute narrowing to R1; manual confirmation required',
            None,
        )
    baseline = r1_at
    later_write = False
    for audit in audits:
        if audit.pk == event_all.pk:
            continue
        if (
            audit.action in NON_WRITE_ACTIONS
            or audit.action in AUTO_JOURNAL_ACTIONS
            or audit.action in m0017.DEFAULT_SEED_ACTIONS
        ):
            continue
        created_at = _as_aware(audit.created_at)
        if created_at is None:
            continue
        if created_at >= baseline:
            later_write = True
            break
    if later_write:
        return (
            'review',
            'model permission changed by R1 migration without journal; later write detected; manual confirmation required',
            None,
        )
    if is_default_manage:
        if _post_cutoff_non_permission_write(audits, cutoff, baseline):
            return (
                'review',
                'post-0017 field edits alongside R1 permission change; manual confirmation required',
                None,
            )
        return ('keep', None, event_all.pk)
    if _post_cutoff_non_permission_write(audits, cutoff, baseline):
        return (
            'review',
            'post-0017 field edits alongside R1 permission change; manual confirmation required',
            None,
        )
    return ('restore', None, event_all.pk)


def evaluate_legacy_restore_candidates(
    apps,
    schema_editor,
    organization_id,
    *,
    legacy_applied_at=None,
):
    """Read-only shared determination used by audit and all write paths.

    Returns trusted restoration targets, rows excluded from built-in
    normalization, pending-review rows, and evidence details.  No database
    writes are performed here.
    """
    using = schema_editor.connection.alias
    Menu = apps.get_model('mzs', 'Menu')
    AccessAudit = apps.get_model('mzs', 'AccessAudit')
    cutoff = legacy_applied_at
    if cutoff is None:
        cutoff = _legacy_0017_applied_at(apps, schema_editor)
    cutoff = _as_aware(cutoff)
    r1_applied_at = _migration_applied_at(schema_editor, '0018_model_menu_permission')
    r1_at = _as_aware(r1_applied_at)

    rows = list(Menu.objects.using(using).filter(organization_id=organization_id))
    reviews = []
    details = []
    provisional_targets = {}
    excluded_row_ids = set()
    trusted_pre_row_ids = set()
    prior_auto_row_ids = set()
    r1_restore_row_ids = set()
    r1_permission_event_ids = {}
    trusted_structure_row_ids = set()
    trusted_structure_changes = {}

    for row in rows:
        audits = _row_audits(AccessAudit, organization_id, row.pk, using)
        if not audits:
            continue
        current = snapshot_menu(row)
        latest_complete = None
        for audit in reversed(audits):
            if audit.action in NON_WRITE_ACTIONS or audit.action in AUTO_JOURNAL_ACTIONS:
                continue
            after = audit.after if isinstance(audit.after, dict) else None
            if _complete_snapshot(after, menu_id=row.pk):
                latest_complete = after
                break

        r1_decision = _r1_model_permission_change(
            AccessAudit,
            organization_id,
            row,
            audits,
            cutoff=cutoff,
            r1_applied_at=r1_applied_at,
            using=using,
        )
        if r1_decision is not None:
            action, reason, trusted_event_pk = r1_decision
            if action == 'review':
                reviews.append({'row_id': row.pk, 'reason': reason})
                details.append({'row_id': row.pk, 'status': 'pending', 'reason': reason})
                continue
            if action == 'keep':
                details.append({
                    'row_id': row.pk,
                    'status': 'already_repaired',
                    'evidence': latest_complete,
                })
                continue
            r1_restore_row_ids.add(row.pk)
            if trusted_event_pk is not None:
                r1_permission_event_ids[row.pk] = trusted_event_pk
            # Judge old-0017 reproducibility as if R1 had not narrowed manage to view.
            current = {**current, 'permission': LEGACY_MODEL_PERMISSION}
            if any(audit.action in AUTO_JOURNAL_ACTIONS for audit in audits):
                structural_changes = _trusted_structural_auto_journal_changes(audits, row)
                if structural_changes is None:
                    reason = (
                        'automatic migration journal is not a continuous '
                        'structure-only change; pending confirmation'
                    )
                    reviews.append({'row_id': row.pk, 'reason': reason})
                    details.append({
                        'row_id': row.pk,
                        'status': 'pending',
                        'reason': reason,
                    })
                    r1_restore_row_ids.discard(row.pk)
                    r1_permission_event_ids.pop(row.pk, None)
                    continue
                trusted_structure_row_ids.add(row.pk)
                trusted_structure_changes[row.pk] = structural_changes

        has_prior_auto = any(audit.action in AUTO_JOURNAL_ACTIONS for audit in audits)
        if has_prior_auto:
            prior_auto_row_ids.add(row.pk)
        if has_prior_auto and row.pk not in r1_restore_row_ids:
            if _has_subsequent_write(audits, cutoff):
                reviews.append({
                    'row_id': row.pk,
                    'reason': 'row changed after automatic migration repair; pending confirmation',
                })
            details.append({
                'row_id': row.pk,
                'status': 'already_repaired',
                'evidence': latest_complete,
            })
            continue

        if cutoff is None:
            # Without a reliable cutoff, a row whose latest complete snapshot
            # differs from current looks like old-0017 damage: report only.
            if latest_complete is not None:
                diff = _shape_diff(current, latest_complete)
                if diff:
                    reviews.append({
                        'row_id': row.pk,
                        'reason': 'reliable 0017 cutoff missing; pending confirmation',
                    })
                    if latest_complete.get('system') is False:
                        excluded_row_ids.add(row.pk)
                    details.append({
                        'row_id': row.pk,
                        'status': 'pending',
                        'reason': 'reliable 0017 cutoff missing; pending confirmation',
                        'diff': diff,
                    })
                else:
                    details.append({'row_id': row.pk, 'status': 'no_change'})
            if row.pk in r1_restore_row_ids:
                provisional_targets[row.pk] = {
                    'permission': LEGACY_MODEL_PERMISSION
                }
                details.append({
                    'row_id': row.pk,
                    'status': 'eligible',
                    'evidence': latest_complete,
                    'diff': {
                        'permission': (
                            snapshot_menu(row).get('permission'),
                            LEGACY_MODEL_PERMISSION,
                        )
                    },
                })
            continue

        evidence, error = _latest_pre_cutoff_evidence(audits, cutoff, menu_id=row.pk)
        if error:
            # A pre-cutoff snapshot exists but is not complete, or cutoff is
            # unreliable.  Never infer missing fields.
            if any(
                _as_aware(audit.created_at) is not None
                and _as_aware(audit.created_at) < cutoff
                and audit.action not in NON_WRITE_ACTIONS
                and audit.action not in AUTO_JOURNAL_ACTIONS
                for audit in audits
            ):
                reviews.append({'row_id': row.pk, 'reason': error})
                details.append({
                    'row_id': row.pk,
                    'status': 'pending',
                    'reason': error,
                })
            continue
        if evidence is None:
            if row.pk in r1_restore_row_ids:
                ignore_audit_pks = None
                if row.pk in r1_permission_event_ids:
                    ignore_audit_pks = {r1_permission_event_ids[row.pk]}
                if _has_subsequent_write(audits, cutoff, ignore_audit_pks=ignore_audit_pks):
                    reason = (
                        'subsequent menu write after 0017 cutoff without pre-migration evidence; '
                        'pending confirmation'
                    )
                    reviews.append({'row_id': row.pk, 'reason': reason})
                    details.append({
                        'row_id': row.pk,
                        'status': 'pending',
                        'reason': reason,
                    })
                    r1_restore_row_ids.discard(row.pk)
                    r1_permission_event_ids.pop(row.pk, None)
                    trusted_structure_row_ids.discard(row.pk)
                    trusted_structure_changes.pop(row.pk, None)
                    continue
                provisional_targets[row.pk] = {
                    'permission': LEGACY_MODEL_PERMISSION
                }
                details.append({
                    'row_id': row.pk,
                    'status': 'eligible',
                    'evidence': None,
                    'diff': {
                        'permission': (
                            snapshot_menu(row).get('permission'),
                            LEGACY_MODEL_PERMISSION,
                        )
                    },
                })
                continue
            if _has_subsequent_write(audits, cutoff):
                reason = (
                    'subsequent menu write after 0017 cutoff without pre-migration evidence; '
                    'pending confirmation'
                )
                reviews.append({'row_id': row.pk, 'reason': reason})
                details.append({
                    'row_id': row.pk,
                    'status': 'pending',
                    'reason': reason,
                })
            continue
        spec = _builtin_spec_for_evidence(evidence, rows=rows)
        if spec is None:
            continue

        ignore_audit_pks = None
        if row.pk in r1_restore_row_ids and row.pk in r1_permission_event_ids:
            ignore_audit_pks = {r1_permission_event_ids[row.pk]}
        if _has_subsequent_write(audits, cutoff, ignore_audit_pks=ignore_audit_pks):
            reviews.append({
                'row_id': row.pk,
                'reason': 'subsequent menu write after 0017 cutoff; pending confirmation',
            })
            if evidence.get('system') is False:
                excluded_row_ids.add(row.pk)
            details.append({
                'row_id': row.pk,
                'status': 'pending',
                'reason': 'subsequent menu write after 0017 cutoff; pending confirmation',
            })
            r1_restore_row_ids.discard(row.pk)
            r1_permission_event_ids.pop(row.pk, None)
            trusted_structure_row_ids.discard(row.pk)
            trusted_structure_changes.pop(row.pk, None)
            continue

        trusted_pre_row_ids.add(row.pk)

        expected = _expected_legacy_0017_state(rows, row, evidence, spec=spec)
        if expected is None:
            reviews.append({
                'row_id': row.pk,
                'reason': 'unable to reproduce old 0017 field transformation; pending confirmation',
            })
            details.append({
                'row_id': row.pk,
                'status': 'pending',
                'reason': 'unable to reproduce old 0017 field transformation; pending confirmation',
            })
            continue
        diff = _shape_diff(current, expected)
        target = _restore_target_from_evidence(evidence)
        if row.pk in r1_restore_row_ids and row.pk in trusted_structure_row_ids:
            first_before = _first_auto_journal_before(audits, row)
            if first_before is None or any(
                first_before.get(field) != expected.get(field)
                for field in STRUCTURAL_SNAPSHOT_FIELDS
            ):
                reason = (
                    'automatic migration journal does not start from the '
                    'reproducible old 0017 structure; pending confirmation'
                )
                reviews.append({'row_id': row.pk, 'reason': reason})
                details.append({
                    'row_id': row.pk,
                    'status': 'pending',
                    'reason': reason,
                })
                r1_restore_row_ids.discard(row.pk)
                r1_permission_event_ids.pop(row.pk, None)
                trusted_structure_row_ids.discard(row.pk)
                trusted_structure_changes.pop(row.pk, None)
                continue
        if row.pk in r1_restore_row_ids:
            # R1 itself bumped the version and only narrowed the explicit manage
            # decision; preserve that decision while validating every other field
            # against the frozen old-0017 transformation.  Structural fields
            # proven changed by a continuous structure-only journal are kept as
            # the repaired structure instead of being forced back to old 0017.
            structural_changes = trusted_structure_changes.get(row.pk, set())
            for field in structural_changes:
                if field in target:
                    target[field] = current.get(field)
            diff = {
                field: change
                for field, change in diff.items()
                if field not in ('permission', 'version')
                and field not in structural_changes
            }
            target = {**target, 'permission': LEGACY_MODEL_PERMISSION}
        if not diff:
            provisional_targets[row.pk] = target
            details.append({
                'row_id': row.pk,
                'status': 'eligible',
                'evidence': evidence,
                'diff': diff,
            })
            continue
        # A row already at its exact restoration target has no net restore
        # diff (it may still need built-in hierarchy normalization).
        target_diff = {
            field: (current.get(field), target.get(field))
            for field in RESTORABLE_FIELDS
            if current.get(field) != target.get(field)
        }
        if not target_diff:
            provisional_targets[row.pk] = target
            details.append({
                'row_id': row.pk,
                'status': 'eligible',
                'evidence': evidence,
                'diff': {},
            })
            continue
        reviews.append({
            'row_id': row.pk,
            'reason': 'current row does not match reproducible old-0017 field diff; pending confirmation',
        })
        if evidence.get('system') is False:
            excluded_row_ids.add(row.pk)
        details.append({
            'row_id': row.pk,
            'status': 'pending',
            'reason': 'current row does not match reproducible old-0017 field diff; pending confirmation',
            'diff': diff,
        })

    # Validate the entire proposed restoration graph before any write.  A row
    # with a missing parent or a cycle is wholly pending, never half-restored.
    active_targets = dict(provisional_targets)
    while active_targets:
        proposed_by_pk = {row.pk: snapshot_menu(row) for row in rows}
        for row_id, target in active_targets.items():
            if row_id in proposed_by_pk:
                proposed_by_pk[row_id].update(target)
        bad = []
        for row_id, target in active_targets.items():
            parent_id = target.get('parent_id')
            if parent_id is not None and parent_id not in proposed_by_pk:
                bad.append((row_id, 'restored parent missing in organization; entire row pending confirmation'))
                continue
            if parent_id == row_id:
                bad.append((row_id, 'restored parent is self; entire row pending confirmation'))
                continue
            if _parent_chain_has_cycle(proposed_by_pk, row_id):
                bad.append((row_id, 'restored parent graph has a cycle; entire row pending confirmation'))
        if not bad:
            break
        for row_id, reason in bad:
            target = active_targets.pop(row_id)
            reviews.append({'row_id': row_id, 'reason': reason})
            if target.get('system') is False:
                excluded_row_ids.add(row_id)
            details.append({'row_id': row_id, 'status': 'pending', 'reason': reason})

    # Check cutoff writes on the rows normalization will actually claim, even
    # when the old pre-0017 snapshot could not identify them on its own.  The
    # snapshot only decides whether restoration is safe; it must not skip the
    # conflict/write check for a row that becomes identifiable later.
    proposed_rows = []
    rows_by_pk = {row.pk: row for row in rows}
    for row in rows:
        snapshot = snapshot_menu(row)
        if row.pk in active_targets:
            snapshot.update(active_targets[row.pk])
        proposed_rows.append(_proposed_row(snapshot))
    try:
        normalization_mapping = m0017._resolve_builtin_identities(
            organization_id,
            proposed_rows,
            {},
            excluded_row_ids=excluded_row_ids,
        )
    except m0017.MenuIdentityConflict:
        normalization_mapping = {}
    else:
        reviewed_row_ids = {item['row_id'] for item in reviews}
        for mapped_row in normalization_mapping.values():
            row_id = mapped_row.pk
            if row_id in reviewed_row_ids:
                continue
            row = rows_by_pk.get(row_id)
            if row is None:
                continue
            audits = _row_audits(AccessAudit, organization_id, row_id, using)
            ignore_audit_pks = None
            if row_id in r1_permission_event_ids:
                ignore_audit_pks = {r1_permission_event_ids[row_id]}
            if _has_subsequent_write(audits, cutoff, ignore_audit_pks=ignore_audit_pks):
                reason = 'subsequent menu write after 0017 cutoff; pending confirmation'
                active_targets.pop(row_id, None)
                reviews.append({'row_id': row_id, 'reason': reason})
                details.append({'row_id': row_id, 'status': 'pending', 'reason': reason})
                reviewed_row_ids.add(row_id)

    return {
        'cutoff': cutoff,
        'targets': active_targets,
        'excluded_row_ids': excluded_row_ids,
        'reviews': reviews,
        'details': details,
        'trusted_pre_row_ids': trusted_pre_row_ids | prior_auto_row_ids,
        'prior_auto_row_ids': prior_auto_row_ids,
        'r1_restore_row_ids': r1_restore_row_ids,
        'r1_permission_event_ids': r1_permission_event_ids,
        'trusted_structure_row_ids': trusted_structure_row_ids,
    }

def _record_reviews(AccessAudit, organization_id, rows_by_pk, reviews, using):
    reported = set()
    for review in reviews:
        row_id = review['row_id']
        marker = (row_id, review['reason'])
        if marker in reported:
            continue
        reported.add(marker)
        row = rows_by_pk.get(row_id)
        if row is None:
            continue
        m0017._record_migration_review(
            AccessAudit,
            organization_id,
            row,
            using,
            review['reason'],
        )


def repair_existing_builtin_menus(
    apps,
    schema_editor,
    *,
    legacy_applied_at=None,
    confirmed_model_permission_row_ids=None,
    organization_ids=None,
    journal_action='menu.migration_0018_repair',
    preserve_order_row_ids=None,
    cleanup_resolved_model_permission_reasons=None,
):
    """Forward-fix an existing 0017 database with organization-level atomicity.

    Trusted pre-0017 evidence is restored only when the cutoff, complete
    snapshot, old-0017 shape, and absence of later writes all agree.  The whole
    organization is preflighted from its proposed restored state before any
    menu write; conflicted organizations keep only review records.
    """
    using = schema_editor.connection.alias
    Organization = apps.get_model('organizations', 'Organization')
    Menu = apps.get_model('mzs', 'Menu')
    AccessAudit = apps.get_model('mzs', 'AccessAudit')
    confirmed_model_permission_row_ids = set(confirmed_model_permission_row_ids or [])
    preserve_order_row_ids = set(preserve_order_row_ids or [])
    if organization_ids is None:
        organization_ids = list(
            Organization.objects.using(using).values_list('pk', flat=True).order_by('pk')
        )
    else:
        organization_ids = sorted(organization_ids)
    skipped = []

    for organization_id in organization_ids:
        with transaction.atomic(using=using):
            # Share the organization row lock used by the menu API so a
            # concurrent API write cannot interleave with preflight/write.
            list(
                Organization.objects.using(using)
                .select_for_update()
                .filter(pk=organization_id)
            )
            evaluation = evaluate_legacy_restore_candidates(
                apps,
                schema_editor,
                organization_id,
                legacy_applied_at=legacy_applied_at,
            )
            rows = list(Menu.objects.using(using).filter(organization_id=organization_id))
            rows_by_pk = {row.pk: row for row in rows}
            _record_reviews(AccessAudit, organization_id, rows_by_pk, evaluation['reviews'], using)
            if evaluation['reviews']:
                # Missing cutoff/evidence, a non-reproducible shape, or a later
                # write means pending confirmation only: do not write menu rows
                # for this organization (not even a partial restoration).
                pending_conflicts = []
                current_proposed = [_proposed_row(snapshot_menu(row)) for row in rows]
                try:
                    m0017._resolve_builtin_identities(
                        organization_id,
                        current_proposed,
                        {},
                        excluded_row_ids=evaluation['excluded_row_ids'],
                    )
                except m0017.MenuIdentityConflict as exc:
                    pending_conflicts = exc.conflicts
                    _record_reviews(
                        AccessAudit,
                        organization_id,
                        rows_by_pk,
                        [
                            {'row_id': item['row_id'], 'reason': item['reason']}
                            for item in pending_conflicts
                        ],
                        using,
                    )
                skipped.append({
                    'organization_id': organization_id,
                    'conflicts': pending_conflicts,
                    'pending_reviews': evaluation['reviews'],
                })
                continue

            proposed_rows = []
            for row in rows:
                snapshot = snapshot_menu(row)
                if row.pk in evaluation['targets']:
                    snapshot.update(evaluation['targets'][row.pk])
                proposed_rows.append(_proposed_row(snapshot))
            try:
                mapping = m0017._resolve_builtin_identities(
                    organization_id,
                    proposed_rows,
                    {},
                    excluded_row_ids=evaluation['excluded_row_ids'],
                )
            except m0017.MenuIdentityConflict as exc:
                conflict_reviews = [
                    {'row_id': conflict['row_id'], 'reason': conflict['reason']}
                    for conflict in exc.conflicts
                ]
                _record_reviews(
                    AccessAudit, organization_id, rows_by_pk, conflict_reviews, using
                )
                skipped.append({
                    'organization_id': organization_id,
                    'conflicts': exc.conflicts,
                })
                continue

            mapping = {
                key: rows_by_pk[proposed.pk]
                for key, proposed in mapping.items()
                if proposed.pk in rows_by_pk
            }
            resolved_model_permission_row_ids = m0017._apply_builtin_upgrade_for_org(
                apps,
                schema_editor,
                organization_id,
                mapping,
                model_permission_repair='audit',
                journal_action=journal_action,
                preserve_order_row_ids=(
                    preserve_order_row_ids
                    | evaluation['trusted_pre_row_ids']
                    | evaluation['trusted_structure_row_ids']
                ),
                confirmed_model_permission_row_ids=confirmed_model_permission_row_ids,
                restoration_targets=evaluation['targets'],
                skip_model_permission_audit_row_ids=evaluation['r1_restore_row_ids'],
            )
            if cleanup_resolved_model_permission_reasons:
                AccessAudit.objects.using(using).filter(
                    organization_id=organization_id,
                    action='menu.migration_review',
                    object_id__in=list(resolved_model_permission_row_ids),
                    after__reason__in=list(cleanup_resolved_model_permission_reasons),
                ).delete()
    return {'skipped_organizations': skipped}


class Migration(migrations.Migration):
    dependencies = [('mzs', '0017_menu_directories')]
    operations = [
        migrations.RunPython(repair_existing_builtin_menus, migrations.RunPython.noop),
    ]
