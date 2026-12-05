"""Local speech recognition for authorized media; temporary files are removed."""
import os
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Optional

from ingestion.models import ExtractedDocument, IngestionError, Segment
from ingestion.validators import parse_youtube_id

_lock = Lock()

@lru_cache(maxsize=1)
def _model():
    from faster_whisper import WhisperModel
    return WhisperModel(os.getenv('WHISPER_MODEL', 'base'), device='cpu', compute_type='int8')


def transcribe(path):
    try:
        with _lock:
            segments, info = _model().transcribe(str(path), beam_size=1, vad_filter=True)
            result = []
            for s in segments:
                if s.start > float(os.getenv('MAX_VIDEO_MINUTES', '180')) * 60:
                    raise IngestionError('Video exceeds transcription duration limit.')
                if s.text.strip():
                    seconds = int(s.start)
                    result.append(Segment(s.text.strip(), section=f'[{seconds//3600:02d}:{seconds%3600//60:02d}:{seconds%60:02d}]'))
            return result, {'transcription': 'faster-whisper', 'language': info.language}
    except IngestionError:
        raise
    except Exception as exc:
        raise IngestionError(f'Audio transcription failed ({type(exc).__name__}). Check media and Faster-Whisper installation.') from exc


def load_video(data, filename, title):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / 'upload.mp4'
        path.write_bytes(data)
        segments, metadata = transcribe(path)
    return ExtractedDocument('video', title, segments, upload_name=filename, metadata=metadata)


def load_youtube_audio(url, title=None, max_video_mb: Optional[float] = None):
    video_id = parse_youtube_id(url)
    canonical = f'https://www.youtube.com/watch?v={video_id}'
    max_video_mb = max_video_mb if max_video_mb is not None else float(os.getenv('MAX_VIDEO_MB', '1024'))
    with TemporaryDirectory() as tmp:
        try:
            from yt_dlp import YoutubeDL
            def check(info, *, incomplete=False):
                duration = info.get('duration')
                if duration is None or duration > float(os.getenv('MAX_VIDEO_MINUTES', '180')) * 60:
                    return 'Unknown or excessive duration'
            opts = {'format': 'bestaudio/best', 'outtmpl': str(Path(tmp)/'audio.%(ext)s'), 'noplaylist': True,
                    'quiet': True, 'socket_timeout': 30, 'retries': 1, 'match_filter': check,
                    'max_filesize': int(max_video_mb * 1048576)}
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(canonical, download=True)
            files = [p for p in Path(tmp).glob('audio.*') if p.is_file() and p.suffix not in ('.part', '.ytdl')]
            if len(files) != 1:
                raise ValueError('No complete audio download')
        except Exception as exc:
            raise IngestionError('Could not download authorized YouTube audio. Please upload the original MP4 or paste a transcript.') from exc
        segments, metadata = transcribe(files[0])
    metadata['video_id'] = video_id
    return ExtractedDocument('youtube', title or info.get('title') or f'YouTube video {video_id}', segments, url=canonical, metadata=metadata)
