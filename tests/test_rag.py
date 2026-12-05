"""Chunking, embeddings, retrieval and the evidence threshold."""
from ingestion.models import Segment
from rag.chunker import chunk_segments, estimate_tokens


def test_chunk_size_and_overlap():
    text = " ".join(f"Sentence {i} talks about topic number {i % 7} in some detail." for i in range(400))
    chunks = chunk_segments([Segment(text)], chunk_size=200, overlap=40)
    assert len(chunks) > 3
    assert all(estimate_tokens(c["text"]) <= 200 for c in chunks)
    assert chunks[0]["text"].split()[-30:] == chunks[1]["text"].split()[:30]


def test_chunks_keep_page_metadata():
    segs = [Segment("Page one text about cells and membranes. " * 30, page=1),
            Segment("Page two text about enzymes and proteins. " * 30, page=2)]
    chunks = chunk_segments(segs, chunk_size=150, overlap=20)
    assert chunks[0]["page_start"] == 1
    assert chunks[-1]["page_end"] == 2


def test_duplicate_chunks_not_created():
    para = "Exactly the same paragraph repeated many times in a sloppy document."
    chunks = chunk_segments([Segment("\n\n".join([para] * 3))], chunk_size=800, overlap=120)
    assert len(chunks) == 1


def test_heading_is_attached_to_each_chunk():
    chapter = "# Chapter 1: Cells\n\n" + ("Cells contain organelles and membranes. " * 100)
    chunks = chunk_segments([Segment(chapter, page=1)], chunk_size=80, overlap=10)
    assert len(chunks) > 1
    assert all(c["section"] == "Chapter 1: Cells" for c in chunks)
    assert all(c["text"].startswith("Chapter 1: Cells\n\n") for c in chunks)


def test_retrieval_finds_relevant_chunk(orch, alice, content):
    hits = orch.retriever.retrieve(alice, content, "Calvin cycle glucose", top_k=3)
    assert hits and "Calvin" in hits[0].text
    assert hits[0].score >= orch.settings.min_similarity


def test_unrelated_query_returns_no_evidence(orch, alice, content):
    assert orch.retriever.retrieve(alice, content, "medieval castles knights", top_k=3) == []


def test_embeddings_are_cached_in_database(orch, alice, content):
    model = orch.embedder.model_name
    ids, matrix = orch.repo.load_embeddings(content, model)
    assert ids and matrix is not None and matrix.shape[0] == len(ids)
    assert orch.repo.chunks_missing_embeddings(content, model) == []
