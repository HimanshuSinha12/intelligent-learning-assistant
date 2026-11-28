"""Agent 1 – Notes Generation Agent: retrieved chunks → structured, cited study notes."""
from __future__ import annotations

from typing import List

from agents import text_utils as tu
from agents.base_agent import BaseAgent, format_chunks, resolve_refs
from orchestration.schemas import KeyTerm, NoteSection, NotesInput, NotesOutput, RetrievedChunk

SECTIONS_BY_DEPTH = {"brief": 3, "standard": 5, "detailed": 8}
BULLETS_BY_DEPTH = {"brief": 2, "standard": 4, "detailed": 6}


def _is_title(topic: str, chunks: List[RetrievedChunk]) -> bool:
    """True when the 'topic' is just the document title (whole-document notes)."""
    return any(topic.strip().lower() == (c.source_title or "").strip().lower() for c in chunks)


class NotesAgent(BaseAgent[NotesInput, NotesOutput]):
    name = "notes_agent"
    prompt_file = "notes_prompt.md"
    output_model = NotesOutput

    def skip_llm(self, inp: NotesInput) -> bool:
        return not inp.chunks  # no evidence → do not ask the model to make things up

    def build_user_message(self, inp: NotesInput) -> str:
        return (
            f"Topic / learning objective: {inp.topic}\n"
            f"Depth: {inp.depth}\nBeginner friendly: {inp.beginner_friendly}\n\n"
            f"Retrieved source chunks:\n{format_chunks(inp.chunks)}\n\nReturn the notes JSON now."
        )

    def postprocess(self, out: NotesOutput, inp: NotesInput) -> NotesOutput:
        if not inp.chunks:
            out.evidence_status = "insufficient"
            out.source_references = []
            return out
        for section in out.sections:
            section.source_references = resolve_refs(section.source_references, inp.chunks)
        for term in out.key_terms:
            term.source_references = resolve_refs(term.source_references, inp.chunks)
        all_refs = list(out.source_references)
        for item in out.sections + out.key_terms:  # type: ignore[operator]
            all_refs.extend(item.source_references)
        out.source_references = resolve_refs(all_refs, inp.chunks)
        if not out.source_references and out.evidence_status == "supported":
            out.evidence_status = "partial"  # nothing could be traced back to a chunk
        return out

    # ------------------------------------------------------------------ offline
    def offline(self, inp: NotesInput) -> NotesOutput:
        if not inp.chunks:
            return NotesOutput(
                title=inp.topic,
                summary=(
                    f"The uploaded material does not contain enough evidence about '{inp.topic}' to write notes. "
                    "Try a different topic wording or add more material."
                ),
                evidence_status="insufficient",
                confidence=0.0,
            )
        chunks: List[RetrievedChunk] = sorted(inp.chunks, key=lambda c: c.chunk_index)
        index = tu.sentence_index(chunks)
        all_sents = [s for s, _, _ in index]
        all_text = " ".join(all_sents)
        chunk_of = {s: c for s, c, _ in index}
        n_bullets = BULLETS_BY_DEPTH[inp.depth]

        # one group per heading in the source; text without headings is split every 6 sentences
        groups: List[dict] = []
        for sent, chunk, heading in index:
            last = groups[-1] if groups else None
            if last and last["heading"] == heading and (heading is not None or len(last["sents"]) < 6):
                group = last
            else:
                group = {"heading": heading, "sents": [], "chunks": []}
                groups.append(group)
            group["sents"].append(sent)
            if all(c.chunk_id != chunk.chunk_id for c in group["chunks"]):
                group["chunks"].append(chunk)

        focus = tu.stems(inp.topic)
        relevant = [g for g in groups if focus & tu.stems(" ".join(g["sents"]) + " " + (g["heading"] or ""))]
        if focus and relevant and len(relevant) < len(groups) and not _is_title(inp.topic, chunks):
            groups = relevant  # a specific topic was asked for: keep only the parts that mention it
            all_sents = [s for g in groups for s in g["sents"]]
            all_text = " ".join(all_sents)

        sections = []
        for group in groups[: SECTIONS_BY_DEPTH[inp.depth]]:
            top = {s for _, s in tu.score_sentences(group["sents"], inp.topic)[:n_bullets]}
            bullets = [s for s in group["sents"] if s in top]  # keep the source order
            if not bullets:
                continue
            heading = group["heading"] or " & ".join(
                k.capitalize() for k in tu.top_keywords(" ".join(group["sents"]), 2)) or "Key ideas"
            sections.append(NoteSection(heading=heading, bullets=bullets,
                                        source_references=[c.as_reference() for c in group["chunks"]]))

        key_terms = []
        for term, sentence in tu.find_definitions(all_sents)[:10]:
            source = chunk_of.get(sentence, chunks[0])
            key_terms.append(KeyTerm(term=term, definition=sentence, source_references=[source.as_reference()]))

        summary_sents = [s for _, s in tu.score_sentences(all_sents, inp.topic)[:3]]
        summary = " ".join(s for s in all_sents if s in summary_sents)
        objectives = [f"Explain what {kt.term} is and why it matters." for kt in key_terms[:4]]
        if not objectives:
            objectives = [f"Describe the main ideas about {k}." for k in tu.top_keywords(all_text, 3)]
        important = tu.important_sentences(all_sents)[:5] or summary_sents[:3]

        return NotesOutput(
            title=f"Study notes: {inp.topic}",
            summary=summary or (all_sents[0] if all_sents else inp.topic),
            learning_objectives=objectives,
            sections=sections,
            key_terms=key_terms,
            examples=tu.example_sentences(all_sents)[:5],
            important_points=important,
            source_references=[c.as_reference() for c in chunks],
            evidence_status="supported" if sections else "insufficient",
            confidence=0.6 if sections else 0.0,
        )
