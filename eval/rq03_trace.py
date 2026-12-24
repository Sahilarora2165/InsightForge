"""Synthetic-only observations around production RAG, with matched retrieval controls."""

from contextlib import ExitStack
from hashlib import sha256
from inspect import signature
from math import isfinite
from random import Random
from time import perf_counter
from unittest.mock import patch

from rq02_capture import AskTrace


class DiagnosticTrace(AskTrace):
    def __init__(self, rag_type, documents, *, probe=False):
        super().__init__(rag_type, documents)
        self.probe = probe
        self.prepared = None
        self.details = {"stages": {}, "vectors": []}

    def instrument(self, stack: ExitStack) -> None:
        from app.services.rag import RRF_K, ModelAnswer
        from pydantic import ValidationError

        super().instrument(stack)

        def observe(name, callback):
            original = getattr(self.rag_type, name)
            parameters = signature(original)

            def wrapped(rag, *args, **kwargs):
                start = perf_counter()
                try:
                    result = original(rag, *args, **kwargs)
                finally:
                    self.details["stages"][name] = (perf_counter() - start) * 1000
                call = parameters.bind(rag, *args, **kwargs)
                call.apply_defaults()
                callback(rag, call.arguments, result)
                return result

            stack.enter_context(patch.object(self.rag_type, name, wrapped))

        def rank_rows(items):
            return [
                {
                    "chunk_id": item.chunk_id,
                    "file_sha256": self.documents[item.document_id],
                    "document_id": item.document_id,
                    "page": item.page_number,
                    "passage": item.text,
                    "score": item.score,
                    "logit": item.reranker_score,
                }
                for item in items
            ]

        for name in ("dense_search", "sparse_search"):
            observe(
                name,
                lambda _, args, rows, name=name: self.details.update(
                    {name: rank_rows(rows)}
                ),
            )

        def hybrid(_, args, rows):
            self.details["retrieval_settings"] = {
                key: args[key] for key in ("top_k", "alpha", "document_ids")
            }
            self.details["candidates"] = rank_rows(rows)
            for channel, weight in (
                ("dense_search", args["alpha"]),
                ("sparse_search", 1 - args["alpha"]),
            ):
                self.details[channel + "_rrf"] = {
                    item["chunk_id"]: weight / (RRF_K + rank)
                    for rank, item in enumerate(self.details[channel], 1)
                }

        def vector(_, args, result):
            self.details["vectors"].append(
                {
                    "input_sha256": sha256(args["text"].encode()).hexdigest(),
                    "shape": len(result),
                    "finite": all(map(isfinite, result)),
                    "sha256": sha256(str(result).encode()).hexdigest(),
                }
            )

        def context(_, args, result):
            content, sources = result
            self.details["context"] = {
                "characters": len(content),
                "approximate_tokens": (len(content) + 3) // 4,
                "sources": {key: item.chunk_id for key, item in sources.items()},
            }

        observe("embed_text", vector)
        observe("hybrid_search", hybrid)
        observe("build_context", context)
        observe(
            "prepare_answer", lambda _, args, value: setattr(self, "prepared", value)
        )
        observe(
            "rerank",
            lambda _, args, rows: self.details.update({"final": rank_rows(rows)}),
        )
        original = self.rag_type._verify_answer

        def verify(output, sources):
            start = perf_counter()
            result = original(output, sources)
            reason = None
            if result is None:
                ids = [item.source_id for item in output.citations]
                if not output.answer.strip() or not ids:
                    reason = "empty answer or citations"
                elif len(set(ids)) != len(ids):
                    reason = "duplicate source"
                elif any(item.source_id not in sources for item in output.citations):
                    reason = "unknown source"
                elif any(
                    not item.quote.strip()
                    or item.quote not in sources[item.source_id].passage
                    for item in output.citations
                ):
                    reason = "quote is not an exact source span"
                else:
                    reason = "answer or marker mismatch"
            self.details.setdefault("verification", []).append(
                {"ms": (perf_counter() - start) * 1000, "rejection": reason}
            )
            return result

        stack.enter_context(
            patch.object(self.rag_type, "_verify_answer", staticmethod(verify))
        )
        encoder = self.rag_type._cross_encoder
        if encoder is not None:
            predict = encoder.predict

            def observed_predict(pairs, *args, **kwargs):
                scores = predict(pairs, *args, **kwargs)
                self.details.setdefault("pair_batches", []).append(
                    {
                        "text_sha256": [
                            sha256(text.encode()).hexdigest() for _, text in pairs
                        ],
                        "logits": [
                            float(score) if isfinite(score) else None
                            for score in scores
                        ],
                    }
                )
                return scores

            stack.enter_context(patch.object(encoder, "predict", observed_predict))

        postprocess = self.details
        postprocess["schema_validation"] = []

        def schemas():
            for attempt in self.generation:
                try:
                    ModelAnswer.model_validate_json(attempt.get("response") or "")
                except ValidationError as error:
                    postprocess["schema_validation"].append(
                        [
                            {"path": list(issue["loc"]), "type": issue["type"]}
                            for issue in error.errors(
                                include_input=False, include_url=False
                            )
                        ]
                    )
                else:
                    postprocess["schema_validation"].append([])

        stack.callback(schemas)

    def matched_retrieval(self, rag, question, top_k):
        settings = self.details.get("retrieval_settings")
        if not settings:
            return None
        if (
            self.probe
            and self.generation
            and self.prepared
            and self.prepared.refusal is None
        ):
            with ExitStack() as stack:
                warm = DiagnosticTrace(type(rag), self.documents)
                warm.instrument(stack)
                rag.generate_answer(question, self.prepared)
            self.details["warm_generation_replay"] = warm.generation
        with ExitStack() as stack:
            direct = DiagnosticTrace(type(rag), self.documents, probe=self.probe)
            direct.instrument(stack)
            candidates = rag.hybrid_search(question, **settings)
            rag.rerank(question, candidates, top_k)
        if self.probe and candidates:
            direct.details["reranker_probe"] = self.reranker_probe(
                rag, question, candidates
            )
            # Re-embed a document from the same index twice, outside API timing.
            vector1 = rag.embed_text(candidates[0].text)
            vector2 = rag.embed_text(candidates[0].text)
            direct.details["document_embedding_probe"] = {
                "dimensions": [len(vector1), len(vector2)],
                "finite": all(map(isfinite, vector1 + vector2)),
                "max_absolute_delta": max(
                    abs(a - b) for a, b in zip(vector1, vector2, strict=True)
                ),
            }
        return direct.details

    @staticmethod
    def reranker_probe(rag, question, candidates):
        encoder = rag.cross_encoder
        pairs = [(question, candidate.text) for candidate in candidates]
        normal = [float(value) for value in encoder.predict(pairs)]
        indices = list(range(len(pairs)))
        Random(318).shuffle(indices)
        shuffled = [
            float(value)
            for value in encoder.predict([pairs[index] for index in indices])
        ]
        singles = [float(encoder.predict([pair])[0]) for pair in pairs]
        if not all(map(isfinite, normal + shuffled + singles)):
            return {"finite": False}
        restored = dict(zip(indices, shuffled, strict=True))
        return {
            "finite": True,
            "pairs": len(pairs),
            "permutation_max_delta": max(
                abs(value - restored[index]) for index, value in enumerate(normal)
            ),
            "singleton_max_delta": max(
                abs(value - other) for value, other in zip(normal, singles, strict=True)
            ),
            "permutation_rank_equal": sorted(
                indices, key=normal.__getitem__, reverse=True
            )
            == sorted(indices, key=restored.__getitem__, reverse=True),
            "singleton_rank_equal": sorted(
                indices, key=normal.__getitem__, reverse=True
            )
            == sorted(indices, key=singles.__getitem__, reverse=True),
        }
