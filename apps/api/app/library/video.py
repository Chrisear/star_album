"""Video / Live Photo derivatives via ffmpeg.

The main photo index stays static-image only. This module produces:
  * a JPEG cover frame that becomes the photo's searchable still, and
  * a browser-playable H.264/AAC MP4 (the original MOV is never served).

ffmpeg is a hard requirement for video sources: a missing binary raises instead
of silently skipping media, so a run never claims videos were processed when
they were not. All output stays inside data_dir/media/video.
"""
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

VIDEO_EXTENSIONS = {'.mov', '.mp4', '.m4v', '.avi', '.mkv'}
LIVE_STILL_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.heic', '.heif'}

# Target a 500 MB deployment ceiling: 720p, CRF 25, and a hard per-clip cap.
MAX_LONG_SIDE = 1280
CRF = '25'
AUDIO_BITRATE = '96k'
MAX_CLIP_SECONDS = 60
TARGET_TOTAL_BYTES = 450 * 1024 * 1024


class VideoToolingError(RuntimeError):
    """ffmpeg/ffprobe unavailable or unusable; never degrade silently."""


def tool_paths():
    ffmpeg = shutil.which('ffmpeg')
    ffprobe = shutil.which('ffprobe')
    if not ffmpeg or not ffprobe:
        missing = 'ffmpeg' if not ffmpeg else 'ffprobe'
        raise VideoToolingError(
            f'{missing} not found on PATH. Video support requires it; install ffmpeg '
            '(winget install Gyan.FFmpeg) and reopen the terminal, then re-run process.')
    return Path(ffmpeg), Path(ffprobe)


def _run(command, timeout=600):
    # ffprobe/ffmpeg emit UTF-8 (file names may contain Chinese). Windows pipes
    # default to the ANSI code page, which raises UnicodeDecodeError and makes
    # stdout None; decode explicitly and tolerate stray bytes.
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                            encoding='utf-8', errors='replace')
    if result.returncode != 0:
        raise VideoToolingError('ffmpeg failed: ' + (result.stderr or '')[-400:])
    return result


def probe(ffprobe, source):
    """Return {duration_ms,width,height,has_audio} for a video file."""
    result = _run([str(ffprobe), '-v', 'error', '-print_format', 'json',
                   '-show_streams', '-show_format', str(source)])
    if not (result.stdout or '').strip():
        raise VideoToolingError('ffprobe produced no output for ' + source.name)
    payload = json.loads(result.stdout or '{}')
    streams = payload.get('streams') or []
    video = next((item for item in streams if item.get('codec_type') == 'video'), None)
    if not video:
        raise VideoToolingError('No video stream in ' + source.name)
    has_audio = any(item.get('codec_type') == 'audio' for item in streams)
    try:
        duration = float((payload.get('format') or {}).get('duration') or video.get('duration') or 0)
    except (TypeError, ValueError):
        duration = 0.0
    width = int(video.get('width') or 0)
    height = int(video.get('height') or 0)
    if width <= 0 or height <= 0:
        raise VideoToolingError('Unreadable dimensions in ' + source.name)
    return {'duration_ms': max(0, int(duration * 1000)), 'width': width,
            'height': height, 'has_audio': has_audio}


def _scale_filter(width, height):
    long_side = max(width, height)
    if long_side <= MAX_LONG_SIDE:
        return None
    if width >= height:
        return f'scale={MAX_LONG_SIDE}:-2'
    return f'scale=-2:{MAX_LONG_SIDE}'


def extract_cover(ffmpeg, source, target, duration_ms):
    """Write a JPEG cover frame; falls back to the first frame for short clips."""
    target.parent.mkdir(parents=True, exist_ok=True)
    seek = min(max(duration_ms / 1000 / 3, 0), 5) if duration_ms else 0
    for stamp in ([f'{seek:.3f}', '0'] if seek else ['0']):
        command = [str(ffmpeg), '-v', 'error', '-y', '-ss', stamp, '-i', str(source),
                   '-frames:v', '1', '-q:v', '3', str(target)]
        try:
            _run(command, timeout=120)
            if target.is_file() and target.stat().st_size > 0:
                return target
        except VideoToolingError:
            continue
    raise VideoToolingError('Could not extract a cover frame from ' + source.name)


def transcode(ffmpeg, source, target, has_audio, duration_ms):
    """Transcode to a streaming-friendly MP4 (faststart, limited length)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    limit = MAX_CLIP_SECONDS if duration_ms > MAX_CLIP_SECONDS * 1000 else None
    command = [str(ffmpeg), '-v', 'error', '-y']
    if limit:
        command += ['-t', str(MAX_CLIP_SECONDS)]
    command += ['-i', str(source)]
    command += ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', CRF,
                '-pix_fmt', 'yuv420p', '-movflags', '+faststart']
    if has_audio:
        command += ['-c:a', 'aac', '-b:a', AUDIO_BITRATE]
    else:
        command += ['-an']
    command += [str(target)]
    _run(command, timeout=1800)
    if not target.is_file() or target.stat().st_size == 0:
        raise VideoToolingError('Transcode produced no output for ' + source.name)
    return target


def sha256_file(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def video_dir(data_dir):
    return Path(data_dir) / 'media' / 'video'


def derivative_name(photo_id, suffix='.mp4'):
    return f'{photo_id}{suffix}'


def discover_pairs(root):
    """Group files by the Live Photo UUID prefix (…_L0_001_…)."""
    stills, videos = [], []
    for path in sorted(Path(root).iterdir()):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix in LIVE_STILL_EXTENSIONS:
            stills.append(path)
        elif suffix in VIDEO_EXTENSIONS:
            videos.append(path)
    def key(path):
        return path.name.split('_L0_')[0] if '_L0_' in path.name else path.stem
    still_keys = {key(path) for path in stills}
    paired, orphans = [], []
    for video in videos:
        (paired if key(video) in still_keys else orphans).append(video)
    return {'stills': stills, 'videos': videos, 'paired': paired, 'orphans': orphans,
            'still_keys': still_keys}
