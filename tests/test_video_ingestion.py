from ingestion import service, youtube_transcript
from ingestion.models import ExtractedDocument, Segment, IngestionError
from tests.conftest import SAMPLE_TEXT
import pytest

def test_mp4(orch, monkeypatch):
    monkeypatch.setattr(service, 'load_video', lambda data, filename, title: ExtractedDocument('video', title, [Segment(SAMPLE_TEXT)], upload_name=filename))
    assert orch.ingestion.from_upload('lecture.mp4', b'fake').document.source_type == 'video'

def test_audio_fallback(orch, monkeypatch):
    def unavailable(*args):
        raise IngestionError('No captions')
    monkeypatch.setattr(service, 'load_youtube', unavailable)
    monkeypatch.setattr(service, 'load_youtube_audio', lambda url, title: ExtractedDocument('youtube', 'Lecture', [Segment(SAMPLE_TEXT)], url=url))
    with pytest.raises(IngestionError):
        orch.ingestion.from_youtube('https://youtu.be/dQw4w9WgXcQ')
    assert orch.ingestion.from_youtube('https://youtu.be/dQw4w9WgXcQ', allow_audio=True).document.source_type == 'youtube'
