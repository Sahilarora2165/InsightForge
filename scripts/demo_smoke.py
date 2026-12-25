#!/usr/bin/env python3
"""Exercise the live, loopback-only demo with synthetic documents and accounts."""

import argparse
import json
import os
import secrets
import subprocess
import time
from email.message import Message
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

QUESTION = "What is the maximum reimbursement for the Redwood Field Lab shuttle?"
FACT = "The maximum reimbursement for the Redwood Field Lab shuttle is $47 per trip."
ABSENT_QUESTION = "What is the warranty period for the orbital telescope mirror?"


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


class DemoSmoke:
    def __init__(self, base_url: str, project: str, env_file: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.compose = ["docker", "compose", "-p", project, "--env-file", env_file]
        self.run_id = uuid4().hex[:10]

    def docker(self, *args: str, env: dict[str, str] | None = None) -> None:
        subprocess.run(self.compose + list(args), check=True, env=env, timeout=300)

    def request(
        self,
        method: str,
        path: str,
        status: int | tuple[int, ...],
        token: str | None = None,
        *,
        payload: dict[str, object] | None = None,
        raw: bytes | None = None,
        content_type: str | None = None,
    ) -> tuple[Any, int, Message]:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        if payload is not None:
            raw = json.dumps(payload).encode()
            content_type = "application/json"
        if content_type:
            headers["Content-Type"] = content_type
        request = Request(self.base_url + path, raw, headers, method=method)
        try:
            response = urlopen(request, timeout=125)
        except HTTPError as error:
            response = error
        with response:
            valid = status if isinstance(status, tuple) else (status,)
            expect(response.status in valid, f"{method} {path} returned {response.status}, expected {valid}")
            body = response.read()
            if response.headers.get_content_type() == "application/json":
                return json.loads(body), response.status, response.headers
            return body, response.status, response.headers

    def provision(self, role: str) -> str:
        email = f"smoke-{self.run_id}-{role}@example.com"
        password = secrets.token_urlsafe(32)
        self.docker(
            "exec", "-T", "-e", "INSIGHTFORGE_USER_PASSWORD", "backend",
            "flask", "create-user", "--role", role, email, f"Smoke {role}",
            env={**os.environ, "INSIGHTFORGE_USER_PASSWORD": password},
        )
        return self.login(email, password)

    def login(self, email: str, password: str) -> str:
        payload = {"email": email, "password": password}
        auth, _, _ = self.request("POST", "/api/auth/login", 200, payload=payload)
        return auth["access_token"]

    def upload(self, token: str, filename: str, text: str, status: int = 202) -> dict[str, Any]:
        boundary = uuid4().hex
        body = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: text/plain\r\n\r\n{text}\r\n--{boundary}--\r\n"
        ).encode()
        return self.request(
            "POST", "/api/documents", status, token, raw=body,
            content_type=f"multipart/form-data; boundary={boundary}",
        )[0]

    def poll(self, token: str, document_id: str) -> None:
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            doc, _, _ = self.request("GET", f"/api/documents/{document_id}", 200, token)
            if doc["status"] == "processed":
                expect(doc["chunk_count"] > 0, "Processed document must have an indexed chunk")
                expect(doc["can_reprocess"] is False, "Demo advertised reprocessing")
                return
            expect(doc["status"] in ("pending", "processing"), f"Indexing ended with {doc['status']}")
            time.sleep(2)
        raise RuntimeError("Document processing timed out")

    def vector_ids(self, document_id: str) -> list[str]:
        program = (
            "import json, sys; "
            "from app.services.rag import RAGService; "
            "rows = RAGService().collection.get(where={'document_id': sys.argv[1]}, include=[]); "
            "print(json.dumps(sorted(rows['ids'])))"
        )
        output = subprocess.check_output(
            self.compose + ["exec", "-T", "backend", "python", "-c", program, document_id],
            text=True, timeout=30,
        )
        ids = json.loads(output)
        expect(ids, "Chroma returned no vectors for the processed document")
        return ids

    def verify_answer(
        self, token: str, document_id: str, collection_id: str, original: str,
    ) -> None:
        answer, _, _ = self.request(
            "POST", "/api/ask", 200, token,
            payload={"question": QUESTION, "collection_id": collection_id},
        )
        expect("47" in answer["answer"] and answer["citations"], f"Expected cited reimbursement, got {answer['answer']!r}")
        content, _, _ = self.request("GET", f"/api/documents/{document_id}/download", 200, token)
        expect(content.decode() == original, "Downloaded document differs from the upload")
        for cite in answer["citations"]:
            expect(cite["document_id"] == document_id and cite["chunk_id"], "Citation identified the wrong document or chunk")
            quote = cite["quote"]
            expect(quote.strip() and quote in cite["passage"] and quote in original, "Citation quote was not verbatim")
        print("PASS ask, downloadable source, and verbatim citations", flush=True)

    def run(self, lifecycle: bool) -> None:
        port = subprocess.check_output(
            self.compose + ["port", "frontend", "80"], text=True, timeout=30,
        ).strip()
        expect(port == f"127.0.0.1:{urlsplit(self.base_url).port or 80}", "Base URL does not match the dedicated Compose project's port")
        self.request("GET", "/", 200)
        ready, _, _ = self.request("GET", "/ready", 200)
        dependencies = ("database", "redis", "chroma", "ollama")
        expect(
            ready["ready"] and all(ready["checks"].get(name) for name in dependencies),
            "Dependency readiness incomplete",
        )
        editor = self.provision("editor")
        viewer = self.provision("viewer")
        admin = self.provision("admin")
        self.request("POST", "/api/auth/register", 403, payload={})
        self.request("GET", "/api/admin/users", 403, admin)
        print("PASS readiness, login, disabled registration and admin API", flush=True)

        original = f"{FACT}\n\nSynthetic validation record {self.run_id}.\n"
        doc = self.upload(editor, "redwood-shuttle.txt", original)
        document_id = doc["id"]
        collection_id = doc["collection_id"]
        expect(collection_id, "Provisioned uploader did not have a private collection")
        self.poll(editor, document_id)
        self.verify_answer(editor, document_id, collection_id, original)

        refusal, _, _ = self.request(
            "POST", "/api/ask", 200, editor,
            payload={"question": ABSENT_QUESTION, "collection_id": collection_id},
        )
        expect(
            not refusal["citations"] and "enough information" in refusal["answer"].lower(),
            f"Expected an evidence refusal, got {refusal['answer']!r}",
        )
        self.request("GET", f"/api/documents/{document_id}/download", 404, viewer)
        self.request("GET", f"/api/documents/{document_id}", 404, admin)
        self.request("POST", "/api/ask", 404, viewer, payload={"question": QUESTION, "collection_id": collection_id})
        self.request("POST", f"/api/documents/{document_id}/reprocess", 403, editor)
        self.request("DELETE", f"/api/documents/{document_id}", 403, editor)
        print("PASS evidence refusal, private document access, and privileged action restrictions", flush=True)

        if lifecycle:
            self.exercise_lifecycle(editor, document_id, collection_id, original)

        for _ in range(10):
            _, status, headers = self.request("POST", "/api/auth/login", (400, 429), payload={})
            if status == 429:
                expect(headers.get("Retry-After"), "Rate limit response omitted Retry-After")
                print("PASS login rate limit", flush=True)
                break
        else:
            raise RuntimeError("Login traffic did not reach the configured rate limit")

    def exercise_lifecycle(
        self, editor: str, document_id: str, collection_id: str, original: str,
    ) -> None:
        vector_ids = self.vector_ids(document_id)
        self.docker("restart", "db", "redis", "chroma", "backend", "worker", "frontend")
        # Recreate Chroma to prove its data survives removal of the container.
        self.docker("up", "-d", "--wait", "--wait-timeout", "120", "--force-recreate", "--no-deps", "chroma")
        self.docker("up", "-d", "--wait", "--wait-timeout", "120", "--no-build")
        expect(self.vector_ids(document_id) == vector_ids, "Chroma vectors changed after container replacement")
        self.verify_answer(editor, document_id, collection_id, original)
        print("PASS Compose restart and Chroma vector persistence after container replacement", flush=True)

        self.docker("stop", "redis")
        recovery_text = f"Synthetic outage recovery for {self.run_id}.\n"
        try:
            ready, _, _ = self.request("GET", "/ready", 503)
            expect(not ready["checks"]["redis"], "Readiness did not identify failed Redis")
            failure = self.upload(editor, "redis-recovery.txt", recovery_text, 503)
            expect(
                failure["status"] == "failed" and "Retry when the broker is available" in failure["message"],
                "Upload did not report a recoverable broker error",
            )
            print("PASS Redis outage returned 503 for readiness and upload", flush=True)
        finally:
            self.docker("up", "-d", "--wait", "--wait-timeout", "120", "--no-build")
        recovered = self.upload(editor, "redis-recovery.txt", recovery_text)
        expect(recovered["id"] == failure["id"], "Retry created a duplicate document")
        self.poll(editor, recovered["id"])
        print("PASS Redis recovery and idempotent upload retry", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--project", required=True, help="Dedicated synthetic-data Compose project")
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--exercise-lifecycle", action="store_true", help="Restart the dedicated stack and stop Redis temporarily")
    args = parser.parse_args()
    url = urlsplit(args.base_url)
    if url.scheme != "http" or url.hostname not in ("localhost", "127.0.0.1"):
        parser.error("Smoke data must be sent to a loopback HTTP endpoint")
    if not args.project.startswith("insightforge-smoke-"):
        parser.error("Use a dedicated project named insightforge-smoke-<unique suffix>")
    DemoSmoke(args.base_url, args.project, args.env_file).run(args.exercise_lifecycle)


if __name__ == "__main__":
    main()
