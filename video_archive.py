"""Keep independent editing copies of generated job videos."""
import hashlib
import shutil
import threading
from pathlib import Path

_lock = threading.Lock()

def archive_video(root, source, job_id):
    root, source = Path(root), Path(source)
    if not job_id or Path(job_id).name != job_id or any(c in job_id for c in '/\\:'):
        raise ValueError('Invalid job ID')
    target = root / '成片视频' / (job_id + '.mp4')
    with _lock:
        target.parent.mkdir(exist_ok=True)
        def digest(path):
            with path.open('rb') as stream:
                return hashlib.file_digest(stream, 'sha256').hexdigest()
        if target.is_file() and digest(source) == digest(target):
            return target
        shutil.copy2(source, target)
        if digest(source) != digest(target):
            raise OSError('视频副本校验失败：' + str(target))
    return target

def backfill(root):
    root = Path(root)
    sources = sorted((root / 'jobs').glob('*/video.mp4'))
    for source in sources:
        archive_video(root, source, source.parent.name)
    return len(sources)
