"""This file and its contents are licensed under the Apache License 2.0. Please see the included NOTICE for copyright information and LICENSE for a copy of the license."""

import ast
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier, Lock
from unittest.mock import Mock

import pytest
from core import version


def read_cached_info(path):
    (assignment,) = ast.parse(path.read_text()).body
    (name,) = assignment.targets
    assert name.id == 'info'
    return ast.literal_eval(assignment.value)


def test_concurrent_version_writes_publish_complete_records(tmp_path, monkeypatch):
    monkeypatch.setattr(version, '__file__', str(tmp_path / 'version.py'))
    target = tmp_path / version.VERSION_FILE
    records = [{'version': f'1.0.{i}', 'message': f'commit {i} "quoted"\n'} for i in range(4)]
    ready_to_publish = Barrier(len(records), timeout=10)
    publish_and_read = Lock()

    def replace(source, destination):
        # All writers have closed their files before any writer publishes.
        ready_to_publish.wait()
        # On Windows an open reader can prevent the next atomic replace.
        with publish_and_read:
            os.replace(source, destination)
            assert read_cached_info(target) in records

    monkeypatch.setattr(version, 'os', Mock(wraps=os, replace=replace))
    with ThreadPoolExecutor(max_workers=len(records)) as pool:
        list(pool.map(version._write_py, records))

    assert read_cached_info(target) in records
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize('failure', ['close', 'replace'])
def test_failed_version_write_keeps_previous_cache_and_cleans_temp_file(tmp_path, monkeypatch, failure):
    monkeypatch.setattr(version, '__file__', str(tmp_path / 'version.py'))
    target = tmp_path / version.VERSION_FILE
    previous = {'version': '1.0.0'}
    version._write_py(previous)

    error = PermissionError(f'{failure} denied')

    if failure == 'close':

        @contextmanager
        def open_with_close_error(*args, **kwargs):
            with open(*args, **kwargs) as file:
                yield file
            raise error

        monkeypatch.setattr(version, 'open', open_with_close_error, raising=False)
    else:
        replace = Mock(side_effect=error)
        monkeypatch.setattr(version, 'os', Mock(wraps=os, replace=replace))

    with pytest.raises(PermissionError) as raised:
        version._write_py({'version': '2.0.0'})

    assert raised.value is error

    assert read_cached_info(target) == previous
    assert list(tmp_path.iterdir()) == [target]
