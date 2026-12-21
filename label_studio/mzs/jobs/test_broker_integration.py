"""Opt-in integration test for the PostgreSQL outbox and a disposable Redis instance."""

import os
import socket
from unittest.mock import patch

import pytest
from django.db import connection
from django.utils import timezone
from redis import Redis
from rq import Queue, SimpleWorker

from .test_jobs import actor  # noqa: F401


@pytest.fixture
def django_db_setup(django_db_setup):
    # Depend on pytest-django's database setup so this patch outlives the test's flush.
    if not os.environ.get('MZS_TEST_REDIS_URL') or connection.vendor != 'postgresql':
        yield
        return

    sql_flush = connection.ops.sql_flush

    def cascade_flush(style, tables, *, reset_sequences=False, allow_cascade=False):
        # Some migrated storage and user tables are absent from Django's flush list.
        return sql_flush(style, tables, reset_sequences=reset_sequences, allow_cascade=True)

    with patch.object(connection.ops, 'sql_flush', cascade_flush):
        yield


@pytest.mark.django_db(transaction=True)
def test_real_redis_dispatch_recovers_after_connection_failure(actor):  # noqa: F811
    from mzs.jobs.dispatcher import dispatch, reconcile
    from mzs.jobs.models import DispatchState, JobOutbox, State
    from mzs.jobs.service import submit
    from mzs.jobs.worker import register_handler

    redis_url = os.environ.get('MZS_TEST_REDIS_URL')
    if not redis_url or connection.vendor != 'postgresql':
        pytest.skip('requires PostgreSQL and MZS_TEST_REDIS_URL pointing to disposable Redis')
    member, project, _, _ = actor
    work = submit(
        member=member, project=project, kind='prelabel', title='Broker recovery', key='real-redis', items={11: 'v1'}
    )
    with socket.socket() as unavailable_socket:
        unavailable_socket.bind(('127.0.0.1', 0))
        unavailable = Redis(host='127.0.0.1', port=unavailable_socket.getsockname()[1], socket_connect_timeout=0.1)
        with patch(
            'mzs.jobs.dispatcher.django_rq.get_queue', return_value=Queue('mzs_prelabel_batch', connection=unavailable)
        ):
            assert dispatch() == 1
        unavailable.close()
    work.refresh_from_db()
    assert work.state == State.QUEUED
    outbox = JobOutbox.objects.get(job=work)
    assert outbox.dispatch_status == DispatchState.PENDING

    broker = Redis.from_url(redis_url)
    queue = Queue(f'mzs-integration-{work.pk}', connection=broker)
    try:
        JobOutbox.objects.filter(pk=outbox.pk).update(next_attempt_at=timezone.now())
        with patch('mzs.jobs.dispatcher.django_rq.get_queue', return_value=queue):
            assert dispatch() == 1
            assert len(queue) == 1
            queue.empty()
            JobOutbox.objects.filter(pk=outbox.pk).update(next_attempt_at=timezone.now())
            reconcile()
            assert dispatch() == 1
        assert len(queue) == 1

        def handler(lease):
            assert lease.publish(item_id=11, outcome='succeeded')

        with register_handler('prelabel', handler):
            SimpleWorker([queue], connection=broker).work(burst=True)
        work.refresh_from_db()
        assert work.state == State.SUCCEEDED
        assert work.processed == work.succeeded == 1
    finally:
        queue.empty()
        broker.close()
