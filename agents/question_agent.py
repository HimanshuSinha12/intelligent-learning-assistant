"""Agent 2 – Question Generation Agent: retrieved chunks → validated, cited quiz."""
from __future__ import annotations

import itertools
import random
import re
import uuid
from typing import Callable, Dict, Iterator, List, Optional

from agents import text_utils as tu
from agents.base_agent import BaseAgent, format_chunks, resolve_refs
from orchestration.schemas import Question, QuizInput, QuizOutput, RetrievedChunk


class InsufficientEvidence(ValueError):
    pass


class QuestionAgent(BaseAgent[QuizInput, QuizOutput]):
    name = "question_agent"
    prompt_file = "question_prompt.md"
    output_model = QuizOutput

    def skip_llm(self, inp: QuizInput) -> bool:
        return not inp.chunks

    def build_user_message(self, inp: QuizInput) -> str:
        return (
            f"Topic: {inp.topic}\nDifficulty: {inp.difficulty}\nNumber of questions: {inp.question_count}\n"
            f"Question types to use: {', '.join(inp.question_types)}\n\n"
            f"Retrieved source chunks:\n{format_chunks(inp.chunks)}\n\nReturn the quiz JSON now."
        )

    def postprocess(self, out: QuizOutput, inp: QuizInput) -> QuizOutput:
        kept = []
        for q in out.questions:
            if q.question_type not in inp.question_types:
                continue
            q.source_references = resolve_refs(q.source_references, inp.chunks)
            if not q.source_references:  # ground uncited questions by retrieval, or drop them
                best = self._best_chunk(q.question_text + " " + q.expected_answer, inp.chunks)
                if best is None:
                    continue
                q.source_references = [best.as_reference()]
            kept.append(q)
        if not kept:
            raise ValueError("none of the generated questions could be grounded in the retrieved chunks")
        out.questions = kept[: inp.question_count]
        out.quiz_id = uuid.uuid4().hex
        for i, q in enumerate(out.questions, start=1):
            q.question_id = f"q{i}"
        return out

    @staticmethod
    def _best_chunk(text: str, chunks: List[RetrievedChunk], min_overlap: float = 0.3) -> Optional[RetrievedChunk]:
        target = tu.stems(text)
        if not target:
            return None
        scored = [(len(target & tu.stems(c.text)) / len(target), c) for c in chunks]
        score, chunk = max(scored, key=lambda x: x[0])
        return chunk if score >= min_overlap else None

    # ------------------------------------------------------------------ offline
    def offline(self, inp: QuizInput) -> QuizOutput:
        if not inp.chunks:
            raise InsufficientEvidence(f"No source evidence was found for '{inp.topic}', so no quiz can be generated.")
        return _OfflineQuizBuilder(inp).build()


class _OfflineQuizBuilder:
    """Builds questions only from sentences that appear in the retrieved chunks (one instance per request)."""

    def __init__(self, inp: QuizInput):
        chunks = sorted(inp.chunks, key=lambda c: c.chunk_index)
        self._inp = inp
        self._rng = random.Random(f"{inp.content_id}|{inp.topic}|{inp.difficulty}|{inp.question_count}")
        index = tu.sentence_index(chunks)
        self._where = {s: (c, h) for s, c, h in index}
        sents = [s for s, _, _ in index]
        # interleave definitions across headings so a whole-document quiz covers every section
        by_heading: Dict[Optional[str], List[tuple]] = {}
        for term, sent in tu.find_definitions(sents):
            by_heading.setdefault(self._where[sent][1], []).append((term, sent))
        self._defs = [d for group in itertools.zip_longest(*by_heading.values()) for d in group if d]
        self._terms = [t for t, _ in self._defs]
        self._keywords = tu.top_keywords(" ".join(sents), 40)
        self._ranked = [s for _, s in tu.score_sentences(sents, inp.topic)]
        self._used: set = set()

    def build(self) -> QuizOutput:
        inp = self._inp
        makers: Dict[str, Callable[[], Iterator[Question]]] = {
            "mcq": self._mcq, "true_false": self._true_false,
            "short_answer": self._short_answer, "conceptual": self._conceptual,
        }
        streams = {t: makers[t]() for t in inp.question_types}
        questions: List[Question] = []
        while len(questions) < inp.question_count and streams:
            for qtype in list(streams):
                try:
                    questions.append(next(streams[qtype]))
                except StopIteration:
                    del streams[qtype]
                if len(questions) >= inp.question_count:
                    break
        if not questions:
            raise InsufficientEvidence("The retrieved material is too short to build questions from.")
        return QuizOutput(title=f"Practice quiz: {inp.topic}", questions=questions)

    def _fresh(self, key: str) -> bool:
        if key in self._used:
            return False
        self._used.add(key)
        return True

    @staticmethod
    def _contains(sentence: str, term: str) -> bool:
        return re.search(rf"\b{re.escape(term)}\b", sentence, re.IGNORECASE) is not None

    def _distractors(self, answer: str, sentence: str, k: int = 3) -> Optional[List[str]]:
        """Other terms from the same material: defined terms first (plausible), then frequent keywords."""
        seen, terms, words = {tu.simple_stem(answer.lower())}, [], []
        for cand, bucket in [(t, terms) for t in self._terms] + [(w.capitalize(), words) for w in self._keywords]:
            key = tu.simple_stem(cand.lower())
            if key in seen or self._contains(sentence, cand):
                continue
            seen.add(key)
            bucket.append(cand)
        terms.sort(key=lambda o: abs(len(o.split()) - len(answer.split())))
        pool = terms[: k + 3] if len(terms) >= k else terms + words[: k * 2]
        return self._rng.sample(pool, k) if len(pool) >= k else None

    def _make(self, qtype: str, text: str, answer: str, explanation: str, sentence: str,
              options: Optional[List[str]] = None) -> Question:
        chunk, heading = self._where[sentence]
        return Question(
            question_type=qtype, question_text=text, options=options or [], expected_answer=answer,
            explanation=explanation, difficulty=self._inp.difficulty, topic=heading or self._inp.topic,
            source_references=[chunk.as_reference()],
        )

    def _mcq(self) -> Iterator[Question]:
        for term, sentence in self._defs:
            masked = tu.mask_term(sentence, term)
            distractors = self._distractors(term, sentence)
            if "_____" in masked and distractors and self._fresh(sentence):
                options = distractors + [term]
                self._rng.shuffle(options)
                yield self._make("mcq", f'Which term correctly fills the blank?\n\n"{masked}"', term,
                                 f'The material states: "{sentence}"', sentence, options)
        for sentence in self._ranked:  # cloze questions on other key sentences
            word = next((w for w in self._keywords[:20] if self._contains(sentence, w)), None)
            distractors = self._distractors(word.capitalize(), sentence) if word else None
            if word and distractors and self._fresh(sentence):
                answer = word.capitalize()
                options = distractors + [answer]
                self._rng.shuffle(options)
                masked = re.sub(rf"\b{re.escape(word)}\b", "_____", sentence, count=1, flags=re.I)
                yield self._make("mcq", f'Which word correctly fills the blank?\n\n"{masked}"', answer,
                                 f'The material states: "{sentence}"', sentence, options)

    def _false_version(self, sentence: str) -> Optional[str]:
        """Swap one term for another term from the same material (a plausible but wrong statement).

        Prefer swapping the subject of a definition ("Mercury is the smallest planet" →
        "Venus is the smallest planet"); never swap in a term whose words already appear
        in the sentence, which would give nonsense like "machine learning is a type of machine learning".
        """
        defined = {sent: term for term, sent in self._defs}
        candidates = [defined[sentence]] if sentence in defined else []
        for pool in (candidates, self._terms, self._keywords[:25]):
            word = next((w for w in pool if self._contains(sentence, w)), None)
            if not word:
                continue
            rest = tu.stems(re.sub(rf"\b{re.escape(word)}\b", " ", sentence, flags=re.I))
            swap = next((w for w in self._terms + self._keywords[:25]
                         if tu.simple_stem(w.lower()) != tu.simple_stem(word.lower())
                         and not self._contains(sentence, w) and not (tu.stems(w) & rest)), None)
            if swap:
                if not any(ch.isupper() for ch in swap[1:]):  # keep acronyms such as NADPH as they are
                    swap = (swap[0].upper() if word[0].isupper() else swap[0].lower()) + swap[1:]
                lead = re.match(rf"^(?:an?|the)\s+{re.escape(word)}\b", sentence, flags=re.I)
                if lead:  # "A limiting factor is…" → "Chlorophyll is…", not "A Chlorophyll is…"
                    return swap[0].upper() + swap[1:] + sentence[lead.end():]
                return re.sub(rf"\b{re.escape(word)}\b", swap, sentence, count=1, flags=re.I)
        return None

    def _true_false(self) -> Iterator[Question]:
        make_false = self._inp.difficulty != "easy"
        defined = {sent for _, sent in self._defs}
        for sentence in self._ranked:
            if sentence in self._used:
                continue
            # false statements come from definitions, where swapping the defined term is clean
            statement = self._false_version(sentence) if make_false and sentence in defined else None
            if statement and self._fresh(sentence):
                make_false = False
                yield self._make("true_false", f"True or false: {statement}", "False",
                                 f'False. The material actually says: "{sentence}"', sentence)
            elif self._fresh(sentence):
                make_false = True
                yield self._make("true_false", f"True or false: {sentence}", "True",
                                 f'True. The material states: "{sentence}"', sentence)

    def _short_answer(self) -> Iterator[Question]:
        for term, sentence in self._defs:
            if self._fresh("sa:" + sentence):
                yield self._make("short_answer", f'In your own words, what does "{term}" mean?', sentence,
                                 f'Key idea from the material: "{sentence}"', sentence)
        for sentence in tu.important_sentences(self._ranked):
            keywords = tu.top_keywords(sentence, 2)
            if keywords and self._fresh("sa:" + sentence):
                yield self._make("short_answer", f'What does the material say about "{keywords[0]}"?', sentence,
                                 f'The material states: "{sentence}"', sentence)

    def _conceptual(self) -> Iterator[Question]:
        """Relationship questions: two defined terms that the material connects in one sentence."""
        candidates = tu.causal_sentences(self._ranked) + self._ranked
        for sentence in candidates:
            found = [t for t in self._terms if self._contains(sentence, t)]
            if len(found) < 2:
                found = found + [w for w in self._keywords[:15] if self._contains(sentence, w)
                                 and all(tu.simple_stem(w) not in tu.stems(f) for f in found)]
            if len(found) >= 2 and self._fresh("c:" + sentence):
                yield self._make(
                    "conceptual", f'Explain how "{found[0]}" and "{found[1]}" are related, according to the material.',
                    sentence, f'A complete answer should capture this idea: "{sentence}"', sentence,
                )
