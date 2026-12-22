"""Chroma 证据检索，按角色、有效期和版本过滤。"""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
from collections import defaultdict
from datetime import date
from pathlib import Path
from uuid import uuid4

import chromadb
from chromadb.config import Settings as ChromaSettings
from pydantic import ValidationError

from agentos.domain.contracts import EvidenceDocument, EvidenceRef
from agentos.errors import EvidenceDataInvalidError, EvidenceUnavailableError

_ASCII_TOKEN = re.compile(r"[a-z0-9]+")
_CJK_RUN = re.compile(r"[\u4e00-\u9fff]+")
_PARAGRAPH_SPLIT = re.compile(r"\n\s*\n")
_VERSION_SPLIT = re.compile(r"[.\-_]")


def _version_key(version: str) -> tuple[tuple[int, object], ...]:
    """将版本文本转换为可比较的键。"""
    parts = [part for part in _VERSION_SPLIT.split(version) if part]
    return tuple((0, int(part)) if part.isdigit() else (1, part.lower()) for part in parts)


class LocalHashingEmbedder:
    """用于小型离线演示的确定性本地向量器。

    它使用字符 n-gram 和 ASCII 词元做带符号的特征哈希，因此无需下载
    向量模型或访问网络即可检索；它有意作为词法基线，而不是语义向量模型。
    """

    def __init__(self, dimension: int = 512) -> None:
        """初始化本地哈希向量器。"""
        if dimension <= 0:
            raise ValueError("dimension must be positive")
        self._dimension = dimension

    def embed(self, text: str) -> list[float]:
        """生成确定性向量。"""
        vector = [0.0] * self._dimension
        for token in self._tokens(text):
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % self._dimension
            sign = 1.0 if digest[4] & 1 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0:
            return vector
        return [value / norm for value in vector]

    @staticmethod
    def _tokens(text: str) -> list[str]:
        """切分查询词元。"""
        lowered = text.lower()
        tokens: list[str] = _ASCII_TOKEN.findall(lowered)
        for run in _CJK_RUN.findall(lowered):
            tokens.extend(run)
            tokens.extend(run[index : index + 2] for index in range(len(run) - 1))
            tokens.extend(run[index : index + 3] for index in range(len(run) - 2))
        return tokens


class ChromaEvidenceProvider:
    """基于本地临时 Chroma 索引的只读证据检索。"""

    def __init__(
        self,
        documents_path: str | Path,
        *,
        top_k: int = 3,
        min_similarity: float = 0.1,
    ) -> None:
        """初始化证据库并加载、索引文档。"""
        if top_k <= 0:
            raise ValueError("top_k must be positive")
        self._documents_path = Path(documents_path)
        self._top_k = top_k
        self._min_similarity = min_similarity
        self._documents = self._load_documents()
        self._embedder = LocalHashingEmbedder()
        self._lock = threading.Lock()
        chroma_settings = ChromaSettings(anonymized_telemetry=False)
        if hasattr(chromadb, "EphemeralClient"):
            self._client = chromadb.EphemeralClient(settings=chroma_settings)
        else:
            self._client = chromadb.Client(settings=chroma_settings)
        self._collection = self._client.create_collection(
            name=f"procurement_evidence_{uuid4().hex[:8]}",
            embedding_function=None,
            metadata={"hnsw:space": "cosine"},
        )
        self._chunks: dict[str, EvidenceRef] = {}
        self._index_documents()

    def retrieve(
        self,
        query: str,
        *,
        allowed_roles: set[str],
        as_of: date | None = None,
    ) -> list[EvidenceRef]:
        """按权限、有效期、版本和相似度检索证据。"""
        query = query.strip()
        if not query:
            return []
        active = self._active_documents(allowed_roles, as_of or date.today())
        if not active:
            return []
        if self._collection.count() == 0:
            return []

        query_embedding = self._embedder.embed(query)
        with self._lock:
            results = self._collection.query(
                query_embeddings=[query_embedding],
                n_results=self._collection.count(),
                include=["distances"],
            )

        ids = results.get("ids", [[]])[0]
        distances = results.get("distances", [[]])[0]
        matches: list[EvidenceRef] = []
        for evidence_id, distance in zip(ids, distances):
            chunk = self._chunks.get(evidence_id)
            if chunk is None:
                continue
            if active.get(chunk.doc_id) != chunk.version:
                continue
            similarity = 1.0 - float(distance)
            if similarity < self._min_similarity:
                continue
            matches.append(chunk)
            if len(matches) >= self._top_k:
                break
        return matches

    def _load_documents(self) -> list[EvidenceDocument]:
        """读取并校验证据文档。"""
        try:
            raw = json.loads(self._documents_path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise EvidenceUnavailableError(
                f"证据文档不存在：{self._documents_path.name}",
                details=[{"evidence_file": str(self._documents_path)}],
            ) from exc
        except OSError as exc:
            raise EvidenceUnavailableError(
                f"无法读取证据文档：{self._documents_path.name}",
                details=[{"evidence_file": str(self._documents_path)}],
            ) from exc
        except json.JSONDecodeError as exc:
            raise EvidenceDataInvalidError(
                f"证据文档不是合法 JSON：{self._documents_path.name}",
                details=[{"error": exc.msg}],
            ) from exc

        if not isinstance(raw, list):
            raise EvidenceDataInvalidError("证据文档必须是 JSON 数组")

        documents: list[EvidenceDocument] = []
        for item in raw:
            try:
                documents.append(EvidenceDocument.model_validate(item))
            except ValidationError as exc:
                raise EvidenceDataInvalidError(
                    "证据文档校验失败",
                    details=[
                        {
                            "errors": exc.errors(
                                include_url=False,
                                include_context=False,
                                include_input=False,
                            )
                        }
                    ],
                ) from exc
        return documents

    def _index_documents(self) -> None:
        """建立本地 Chroma 索引。"""
        if not self._documents:
            return

        ids: list[str] = []
        documents: list[str] = []
        metadatas: list[dict[str, str | int]] = []
        embeddings: list[list[float]] = []

        for document in self._documents:
            chunks = [
                chunk.strip()
                for chunk in _PARAGRAPH_SPLIT.split(document.content)
                if chunk.strip()
            ]
            for chunk_index, chunk in enumerate(chunks):
                evidence_id = f"{document.doc_id}@{document.version}#{chunk_index}"
                locator = f"{document.doc_id}@{document.version}#chunk-{chunk_index}"
                reference = EvidenceRef(
                    evidence_id=evidence_id,
                    doc_id=document.doc_id,
                    title=document.title,
                    source=document.source,
                    version=document.version,
                    effective_from=document.effective_from,
                    effective_to=document.effective_to,
                    permission=document.permission,
                    snippet=chunk,
                    locator=locator,
                )
                self._chunks[evidence_id] = reference
                ids.append(evidence_id)
                documents.append(chunk)
                metadatas.append(
                    {
                        "doc_id": document.doc_id,
                        "title": document.title,
                        "source": document.source,
                        "version": document.version,
                        "effective_from": document.effective_from.isoformat(),
                        "effective_to": (
                            document.effective_to.isoformat()
                            if document.effective_to is not None
                            else ""
                        ),
                        "permission": document.permission,
                        "chunk_index": chunk_index,
                        "locator": locator,
                    }
                )
                embeddings.append(self._embedder.embed(chunk))

        self._collection.add(
            ids=ids,
            documents=documents,
            metadatas=metadatas,
            embeddings=embeddings,
        )

    def _active_documents(
        self,
        allowed_roles: set[str],
        as_of: date,
    ) -> dict[str, str]:
        """筛选当前有效且可用的文档。"""
        by_doc: dict[str, list[EvidenceDocument]] = defaultdict(list)
        for document in self._documents:
            if (
                document.permission != "public"
                and document.permission not in allowed_roles
            ):
                continue
            if document.effective_from > as_of:
                continue
            if document.effective_to is not None and document.effective_to < as_of:
                continue
            by_doc[document.doc_id].append(document)

        active: dict[str, str] = {}
        for doc_id, versions in by_doc.items():
            selected = max(
                versions,
                key=lambda item: (item.effective_from, _version_key(item.version)),
            )
            active[doc_id] = selected.version
        return active
