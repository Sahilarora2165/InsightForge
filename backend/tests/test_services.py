"""Unit tests for service modules."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from app.core.config import Settings
from app.core.security import hash_password, verify_password
from app.services import rag
from app.services.ingest import IngestService


class TestAuthService:
    def test_password_hash_verification(self) -> None:
        password = "mysecretpassword"
        hashed = hash_password(password)
        assert hashed != password
        assert verify_password(password, hashed)
        assert not verify_password("wrongpassword", hashed)

    def test_password_hash_uniqueness(self) -> None:
        assert hash_password("mysecretpassword") != hash_password("mysecretpassword")


class TestIngestService:
    def test_chunk_text(self) -> None:
        service = IngestService()
        service.chunk_size = 100
        service.chunk_overlap = 20
        source = [
            {"text": "This is a test sentence. " * 100, "page": 2, "paragraph": 3}
        ]
        chunks = service._chunk_text(source, "fixture.txt")
        assert len(chunks) > 1
        assert all(0 < chunk["token_count"] <= 100 for chunk in chunks)
        assert all(chunk["page"] == 2 and chunk["paragraph"] == 3 for chunk in chunks)

    def test_extract_text_from_txt(self, tmp_path: Path) -> None:
        path = tmp_path / "fixture.txt"
        path.write_text("First paragraph.\n\nSecond paragraph.", encoding="utf-8")
        content, page_count = IngestService()._extract_text_file(str(path))
        assert page_count == 1
        assert content == [
            {"text": path.read_text(), "page": None, "paragraph": 1},
        ]


class TestRAGService:
    @pytest.mark.parametrize(
        ("alpha", "ids", "scores"),
        [
            (0, ["sparse", "shared"], [1 / 61, 1 / 62]),
            (0.6, ["shared", "dense"], [1 / 62, 0.6 / 61]),
            (1, ["dense", "shared"], [1 / 61, 1 / 62]),
        ],
    )
    def test_reciprocal_rank_fusion(
        self,
        monkeypatch: pytest.MonkeyPatch,
        chroma_client: Mock,
        alpha: float,
        ids: list[str],
        scores: list[float],
    ) -> None:
        shared = rag.SearchResult(
            "shared", "doc", "Fixture", "Shared text", 1, None, 0.9
        )
        dense_only = rag.SearchResult(
            "dense", "doc", "Fixture", "Dense text", 1, None, 0.8
        )
        sparse_only = rag.SearchResult(
            "sparse", "doc", "Fixture", "Sparse text", 1, None, 0.7
        )
        service = rag.RAGService()
        monkeypatch.setattr(
            service, "dense_search", Mock(return_value=[dense_only, shared])
        )
        monkeypatch.setattr(
            service, "sparse_search", Mock(return_value=[sparse_only, shared])
        )
        fused = service.hybrid_search(
            "fixture", top_k=2, alpha=alpha, document_ids=("doc",)
        )
        assert [result.chunk_id for result in fused] == ids
        assert [result.score for result in fused] == pytest.approx(scores)
        assert [shared.score, dense_only.score, sparse_only.score] == [0.9, 0.8, 0.7]

    def test_generate_embedding(
        self, monkeypatch: pytest.MonkeyPatch, chroma_client: Mock
    ) -> None:
        response = Mock()
        response.json.return_value = {"embeddings": [[0.1, 0.2] * 384]}
        monkeypatch.setattr(rag.RAGService, "_verify_model", lambda self: None)
        post = Mock(return_value=response)
        monkeypatch.setattr(rag.requests, "post", post)
        service = rag.RAGService()

        assert service.embed_text("test text") == [0.1, 0.2] * 384
        post.assert_called_once_with(
            f"{service.ollama_host}/api/embed",
            json={
                "model": service.embed_model,
                "input": [rag.QUERY_PREFIX + "test text"],
                "truncate": False,
            },
            timeout=30,
        )


class TestConfigSettings:
    def test_settings_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SECRET_KEY", "local-fixture-config-value")
        monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
        settings = Settings(_env_file=None)
        assert settings.SECRET_KEY == "local-fixture-config-value"
        assert settings.DATABASE_URL == "sqlite:///:memory:"

    def test_default_settings(self, monkeypatch: pytest.MonkeyPatch) -> None:
        for name in (
            "JWT_ACCESS_TOKEN_EXPIRES",
            "JWT_REFRESH_TOKEN_EXPIRES",
            "MAX_UPLOAD_SIZE",
        ):
            monkeypatch.delenv(name, raising=False)
        settings = Settings(_env_file=None)
        assert settings.jwt_access_expires.total_seconds() == 3600
        assert settings.jwt_refresh_expires.total_seconds() == 604800
        assert settings.MAX_UPLOAD_SIZE == 52_428_800


def test_real_batch_contract_and_digest(monkeypatch):
    service = rag.RAGService()
    tags = Mock()
    tags.json.return_value = {
        "models": [{"name": "nomic-embed-text:v1.5", "digest": rag.EMBEDDING_DIGEST}]
    }
    service.embed_model = "nomic-embed-text:v1.5"
    monkeypatch.setattr(rag.requests, "get", Mock(return_value=tags))
    post = Mock()
    monkeypatch.setattr(rag.requests, "post", post)
    vectors = [[i + 1.0] * 768 for i in range(3)]
    post.return_value.json.side_effect = [
        {"embeddings": vectors[:2]},
        {"embeddings": vectors[2:]},
    ]
    assert service.embed_texts_batch(["A", "B", "C"], 2) == vectors
    assert [call.kwargs["json"]["input"] for call in post.call_args_list] == [
        [rag.DOCUMENT_PREFIX + "A", rag.DOCUMENT_PREFIX + "B"],
        [rag.DOCUMENT_PREFIX + "C"],
    ]
    assert all(call.kwargs["json"]["truncate"] is False for call in post.call_args_list)
    post.return_value.json.side_effect = None
    for bad in [[], [[1]], [[0] * 768], [[float("nan")] * 768], vectors]:
        post.return_value.json.return_value = {"embeddings": bad}
        with pytest.raises(ValueError, match="Invalid embedding"):
            service.embed_texts_batch(["A"])
    with pytest.raises(ValueError):
        service.embed_texts_batch(["A"], 9)
    tags.json.return_value["models"][0]["digest"] = "changed"
    with pytest.raises(ValueError, match="digest"):
        service.embed_text("A")


@pytest.mark.parametrize(
    "field", ["DOCUMENT_PREFIX", "QUERY_PREFIX", "EMBEDDING_DIGEST"]
)
def test_preprocessing_invalidates_version(field, monkeypatch):
    before = IngestService._index_version("doc", "model", [])
    monkeypatch.setattr(rag, field, "different")
    assert IngestService._index_version("doc", "model", []) != before
