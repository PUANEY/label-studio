import hashlib
import json
import mimetypes
import os
import re
import shutil
import zipfile
from datetime import timedelta
from pathlib import Path
from urllib.parse import unquote, urlsplit

import ijson
from data_export.mixins import write_json_array
from django.conf import settings
from django.utils import timezone
from django.utils.text import slugify
from mzs.access.api_base import AccessError

from .formats import converter_for
from .snapshot import SourceChanged, file_identity
from .storage import digest, max_bytes


def copy_verified(source, target):
    path = Path(source["path"])
    try:
        if path.parent.resolve() != path.parent:
            raise SourceChanged
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        raise SourceChanged from exc
    with os.fdopen(fd, "rb") as stream:
        if file_identity(os.fstat(stream.fileno())) != source["identity"]:
            raise SourceChanged
        with target.open("xb") as output:
            remaining = source["identity"][2]
            while remaining:
                chunk = stream.read(min(1024**2, remaining))
                if not chunk:
                    raise SourceChanged
                output.write(chunk)
                remaining -= len(chunk)
        if file_identity(os.fstat(stream.fileno())) != source["identity"]:
            raise SourceChanged


def prepare_input(delivery, snapshot, meta, work, converter):
    source = snapshot / "tasks.json"
    if delivery.format in ("JSON", "CSV"):
        return source, {}
    uploads = work / "inputs" / "1"
    uploads.mkdir(parents=True)
    key = converter._data_keys[0]
    names = {}

    def rows():
        with source.open("rb") as stream:
            for item in ijson.items(stream, "item", use_float=True):
                task_id = item["id"]
                media = meta["media"].get(str(task_id))
                raw = item["data"].get(key)
                if not isinstance(raw, str) or not raw:
                    raise SourceChanged
                name = media["name"] if media else Path(unquote(urlsplit(raw).path)).name
                stem = slugify(Path(name).stem)[:100] or "media"
                suffix = Path(name).suffix.lower()
                if not re.fullmatch(r"\.[a-z0-9]{1,10}", suffix):
                    suffix = ""
                if delivery.format == "ASR_MANIFEST":
                    stem = f"{task_id}-{stem}"
                if stem in names:
                    raise AccessError("CONVERSION_FAILED", "Source names collide after normalization.")
                names[stem] = raw
                name = stem + suffix
                if media:
                    copy_verified(media, uploads / name)
                else:
                    # YOLO uses the source stem for label names. A private placeholder avoids the SDK's URL cache prefix.
                    (uploads / name).touch(exist_ok=False)
                item["data"][key] = f"/data/upload/1/{name}"
                yield item

    target = work / "input.json"
    with target.open("wb") as stream:
        write_json_array(rows(), stream)
    return target, names


class NoNetwork:
    def get(self, *args, **kwargs):
        raise SourceChanged("Conversion only accepts verified local inputs.")


def convert(delivery, snapshot, work):
    meta = json.loads((snapshot / "snapshot.json").read_text(encoding="utf-8"))
    output = work / "output"
    output.mkdir()
    # ASR needs verified audio to calculate duration even when the audio is excluded from the package.
    converter = converter_for(
        meta["xml"],
        upload_dir=str(work / "inputs"),
        http_session=NoNetwork(),
        download_resources=delivery.include_media or delivery.format == "ASR_MANIFEST",
    )
    source, names = prepare_input(delivery, snapshot, meta, work, converter)
    converter.convert(str(source), str(output), delivery.format, is_dir=False)
    if delivery.format == "ASR_MANIFEST":
        manifest = output / 'manifest.json'
        emitted = set()
        rewritten = work / 'asr-references.json'
        with manifest.open(encoding='utf-8') as stream, rewritten.open('w', encoding='utf-8') as target:
            for line in stream:
                entry = json.loads(line)
                stem = Path(entry['audio_filepath']).stem
                emitted.add(stem)
                if not delivery.include_media and stem in names:
                    entry['audio_filepath'] = names[stem]
                    target.write(json.dumps(entry, ensure_ascii=False) + '\n')
        if names.keys() != emitted:
            raise AccessError("CONVERSION_FAILED", "The ASR converter omitted one or more tasks.")
        if not delivery.include_media:
            rewritten.replace(manifest)
            shutil.rmtree(output / 'audio')
    if delivery.format.startswith('YOLO'):
        if names.keys() != {file.stem for file in (output / 'labels').glob('*.txt')}:
            raise AccessError("CONVERSION_FAILED", "The YOLO converter omitted one or more tasks.")
        if delivery.include_media and names.keys() != {file.stem for file in (output / "images").iterdir()}:
            raise SourceChanged
    return meta, output


def package(delivery, meta, output, staged):
    paths = sorted(path for path in output.rglob("*") if path.is_file())
    if not paths or sum(path.stat().st_size for path in paths) > max_bytes():
        raise AccessError("RATE_LIMITED", "Delivery output is empty or exceeds the size limit.", 429)
    entries = []
    for path in paths:
        rel = path.relative_to(output).as_posix()
        if path.is_symlink() or not re.fullmatch(r"[A-Za-z0-9_.\-/]+", rel):
            raise AccessError("CONVERSION_FAILED", "Unsafe package member.")
        entries.append(
            dict(
                relative_path=rel,
                content_type=mimetypes.guess_type(path.name)[0] or "application/octet-stream",
                **digest(path),
            )
        )
    if len(paths) == 1:
        suffix = paths[0].suffix
        package_path = staged / f"package{suffix}"
        shutil.copyfile(paths[0], package_path)
        content_type = entries[0]["content_type"]
    else:
        suffix = ".zip"
        package_path = staged / "package.zip"
        with zipfile.ZipFile(package_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path, entry in zip(paths, entries):
                archive.write(path, entry["relative_path"])
        content_type = "application/zip"
    if package_path.stat().st_size > max_bytes():
        raise AccessError("RATE_LIMITED", "Package exceeds the size limit.", 429)
    info = dict(filename=f"{delivery.job.number}{suffix}", **digest(package_path))
    manifest = dict(
        schema_version=1,
        delivery_id=str(delivery.pk),
        project_id=delivery.project_id,
        format=delivery.format,
        captured_at=meta["captured_at"],
        config_digest=hashlib.sha256(meta["xml"].encode()).hexdigest(),
        task_count=delivery.task_count,
        package=info,
        files=entries,
    )
    manifest_path = staged / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    expires = timezone.now() + timedelta(seconds=int(getattr(settings, "MZS_DELIVERY_FILE_TTL_SECONDS", 7 * 86400)))
    return [
        (
            package_path.name,
            dict(kind="package", content_type=content_type, expires_at=expires, **info),
        ),
        (
            manifest_path.name,
            dict(
                kind="manifest",
                content_type="application/json; charset=utf-8",
                filename=f"{delivery.job.number}-manifest.json",
                expires_at=expires,
                **digest(manifest_path),
            ),
        ),
    ]
