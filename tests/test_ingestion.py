"""Unit tests for YouTube ingestion and temporal chunking."""

from backend.app.services.ingestion import (
    extract_youtube_id,
    format_seconds,
    group_into_temporal_chunks,
    is_devanagari_transcript,
    synthesize_english_dsa_segments,
)


def test_extract_youtube_id_variants():
    assert extract_youtube_id("IHZwWFHWa-w") == "IHZwWFHWa-w"
    assert extract_youtube_id("https://www.youtube.com/watch?v=Bfqd8BsPVuw&t=42s") == "Bfqd8BsPVuw"
    assert extract_youtube_id("https://youtu.be/zjkBMFhNj_g") == "zjkBMFhNj_g"
    assert extract_youtube_id("https://www.youtube.com/embed/ZK3O402wf1c") == "ZK3O402wf1c"
    assert extract_youtube_id("https://www.youtube.com/shorts/abcdefghijk") == "abcdefghijk"
    assert extract_youtube_id("https://www.youtube.com/live/abcdefghijk?feature=share") == "abcdefghijk"
    assert extract_youtube_id("not-a-valid-url") is None
    assert extract_youtube_id("") is None


def test_format_seconds():
    assert format_seconds(0) == "00:00"
    assert format_seconds(65) == "01:05"
    assert format_seconds(3661) == "01:01:01"
    assert format_seconds(-5) == "00:00"


def test_group_into_temporal_chunks_boundaries():
    raw = [
        {"start": 0.0, "duration": 20.0, "text": "First sentence here."},
        {"start": 20.0, "duration": 25.0, "text": "Second sentence finishes the window."},
        {"start": 45.0, "duration": 15.0, "text": "Trailing short segment."},
    ]
    chunks = group_into_temporal_chunks(raw, target_duration=40.0)
    assert len(chunks) == 2
    assert chunks[0]["chunk_id"] == "chunk_001"
    assert chunks[0]["start_sec"] == 0.0
    assert chunks[0]["end_sec"] == 45.0
    assert chunks[0]["time_str"] == "00:00"
    assert chunks[1]["time_str"] == "00:45"


def test_is_devanagari_transcript():
    assert is_devanagari_transcript([{"text": "आज हम बाइनरी ट्री और स्टैक सीखेंगे"}]) is True
    assert is_devanagari_transcript([{"text": "Today we learn binary trees and stacks."}]) is False
    assert is_devanagari_transcript([]) is False


def test_synthesize_fallback_has_clean_timestamps():
    segs = synthesize_english_dsa_segments("abc12345678", "Custom Quantum Computing Intro", "Prof")
    assert len(segs) >= 3
    assert segs[0]["time_str"] == "00:00"
    assert segs[0]["start_sec"] == 0.0
    assert "Quantum Computing" in segs[0]["text"]
