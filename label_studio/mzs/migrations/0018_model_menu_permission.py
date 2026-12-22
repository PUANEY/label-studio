from types import SimpleNamespace

from django.db import migrations, transaction
from django.db.migrations.recorder import MigrationRecorder
from django.utils import timezone

import importlib

m0017 = importlib.import_module('mzs.migrations.0017_menu_directories')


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


def _complete_snapshot(value):
    return isinstance(value, dict) and all(field in value for field in REQUIRED_PRE_EVIDENCE_FIELDS)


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


def _has_subsequent_write(audits, cutoff):
    cutoff = _as_aware(cutoff)
    if cutoff is None:
        return False
    for audit in audits:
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


def _latest_pre_cutoff_evidence(audits, cutoff):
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
    if not _complete_snapshot(after):
        return None, 'incomplete pre-0017 audit snapshot; pending confirmation'
    return after, None


def _expected_legacy_0017_state(rows, row, evidence):
    """Reproduce the exact field shape written by the baseline 0017 migration."""
    key = evidence.get('key')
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
                else LEGACY_0017_DEFAULTS[key]['permission']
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
    if any(audit.action in AUTO_JOURNAL_ACTIONS for audit in audits):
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
    if r1_at is not None and event_at is not None and event_at <= r1_at:
        baseline = r1_at
        inclusive = True
    else:
        # Some test databases carry an old recorder timestamp from initial
        # migration setup.  Treat the authoritative event as the cutoff then.
        baseline = event_at
        inclusive = False
    if baseline is None:
        return None
    later_write = False
    for audit in audits:
        if (
            audit.action in NON_WRITE_ACTIONS
            or audit.action in AUTO_JOURNAL_ACTIONS
            or audit.action in m0017.DEFAULT_SEED_ACTIONS
        ):
            continue
        created_at = _as_aware(audit.created_at)
        if created_at is None:
            continue
        if (created_at >= baseline) if inclusive else (created_at > baseline):
            later_write = True
            break
    if later_write:
        return (
            'review',
            'model permission changed by R1 migration without journal; later write detected; manual confirmation required',
        )
    if is_default_manage:
        if _post_cutoff_non_permission_write(audits, cutoff, baseline):
            return (
                'review',
                'post-0017 field edits alongside R1 permission change; manual confirmation required',
            )
        return ('keep', None)
    if _post_cutoff_non_permission_write(audits, cutoff, baseline):
        return (
            'review',
            'post-0017 field edits alongside R1 permission change; manual confirmation required',
        )
    return ('restore', None)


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
            if _complete_snapshot(after):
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
            action, reason = r1_decision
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
            # Judge old-0017 reproducibility as if R1 had not narrowed manage to view.
            current = {**current, 'permission': LEGACY_MODEL_PERMISSION}

        has_prior_auto = any(audit.action in AUTO_JOURNAL_ACTIONS for audit in audits)
        if has_prior_auto:
            prior_auto_row_ids.add(row.pk)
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

        evidence, error = _latest_pre_cutoff_evidence(audits, cutoff)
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
        if evidence.get('key') not in BUILTIN_SPECS_BY_KEY:
            continue

        if _has_subsequent_write(audits, cutoff):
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
            continue

        trusted_pre_row_ids.add(row.pk)

        expected = _expected_legacy_0017_state(rows, row, evidence)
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
        if row.pk in r1_restore_row_ids:
            # R1 itself bumped the version and only narrowed the explicit manage
            # decision; preserve that decision while validating every other field
            # against the frozen old-0017 transformation.
            diff = {
                field: change
                for field, change in diff.items()
                if field not in ('permission', 'version')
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

    return {
        'cutoff': cutoff,
        'targets': active_targets,
        'excluded_row_ids': excluded_row_ids,
        'reviews': reviews,
        'details': details,
        'trusted_pre_row_ids': trusted_pre_row_ids | prior_auto_row_ids,
        'prior_auto_row_ids': prior_auto_row_ids,
        'r1_restore_row_ids': r1_restore_row_ids,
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
            m0017._apply_builtin_upgrade_for_org(
                apps,
                schema_editor,
                organization_id,
                mapping,
                model_permission_repair='audit',
                journal_action=journal_action,
                preserve_order_row_ids=preserve_order_row_ids
                | evaluation['trusted_pre_row_ids'],
                confirmed_model_permission_row_ids=confirmed_model_permission_row_ids,
                restoration_targets=evaluation['targets'],
                skip_model_permission_audit_row_ids=evaluation['r1_restore_row_ids'],
            )
    return {'skipped_organizations': skipped}


class Migration(migrations.Migration):
    dependencies = [('mzs', '0017_menu_directories')]
    operations = [
        migrations.RunPython(repair_existing_builtin_menus, migrations.RunPython.noop),
    ]
