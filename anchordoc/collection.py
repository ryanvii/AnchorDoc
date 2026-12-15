"""Multi-PDF audits. All public references use document ID and physical page."""

from __future__ import annotations

import json
import re
from functools import cached_property
from pathlib import Path
from typing import Any

from .adjudicate.compliance import _contains, audit_item
from .docbase import PdfDocument
from .index import DocumentIndex
from .retrieve.statements import StatementPages, needs, route_filings
from .runtime import tokenize, verify_quote
from .runtime.llm import LLMClient
from .verify import verify_claim, verify_operand


class DocumentSet:
    """Keep requirements and replacements out of the submission search index."""

    def __init__(self, documents: dict[str, PdfDocument], roles: dict[str, str]):
        if not documents or documents.keys() != roles.keys():
            raise ValueError("Every document needs exactly one role")
        if not all(re.fullmatch(r"[\w.-]+", key) for key in documents):
            raise ValueError("Use unique document IDs without spaces or slashes")
        if not set(roles.values()) <= {"rule", "amendment", "evidence"}:
            raise ValueError("Expected rule, amendment or evidence")
        self.documents = dict(documents)
        self.roles = dict(roles)
        self.refs = [
            (key, p)
            for key, doc in documents.items()
            if roles[key] == "evidence"
            for p in range(1, doc.num_pages + 1)
        ]
        if not self.refs:
            raise ValueError("At least one evidence page is required")
        self._pages = PdfDocument.from_pages([documents[k].page_text(p) for k, p in self.refs])
        self._pages.toc_bookmarks = [(1, key, i) for i, (key, page) in enumerate(self.refs, 1) if page == 1]
        self._offsets = {key: i - 1 for _, key, i in self._pages.toc_bookmarks}
        # Preserve internal section boundaries when concatenating evidence. Never
        # let a document-local bookmark replace the file's physical offset.
        self._pages.toc_bookmarks = [
            entry
            for key, offset in self._offsets.items()
            for entry in [(1, key, offset + 1)] + [
                (level + 1, title, offset + p)
                for level, title, p in documents[key].toc_bookmarks
                if 1 <= p <= documents[key].num_pages
            ]
        ]

    @cached_property
    def _index(self):
        return DocumentIndex(self._pages)

    def _rank(self, query: str, k: int, mode: str) -> list[int]:
        if not query.strip() or type(k) is not int or k < 1:
            raise ValueError("Expected a question and positive page limit")
        tokens = tokenize(query)
        scores = self._index.bm_raw.get_scores(tokens)
        if mode not in {"collection", "cards", "bm25_id", "bm25"}:
            raise ValueError("Unknown search mode")
        if mode in {"collection", "cards"}:
            cards = self._index.bm_card.get_scores(tokens)
            scores = [a + b for a, b in zip(scores, cards)]
        if mode in {"collection", "bm25_id"}:
            # File identifiers help disambiguate similar filings. Never use them
            # as evidence or return pages with no textual or structural match.
            words = re.findall(r"[^\W_]+", query.casefold())
            phrases = {"".join(words[i : i + n]) for i in range(len(words)) for n in range(1, 5)}
            years = set(re.findall(r"(?:19|20)\d{2}", query))
            peak = max(scores, default=0)
            bonus = {}
            for key in self.documents:
                parts = re.findall(r"[^\W_]+", key.casefold())
                label = any(len(s) >= 2 and not s.isdigit() and s in phrases for s in parts)
                dated = any(y in key for y in years)
                bonus[key] = peak * (float(label) + 0.35 * dated)
            scores = [score + bonus[key] if score > 0 else 0 for score, (key, _) in zip(scores, self.refs)]
        return [
            p for p in sorted(range(1, len(scores) + 1), key=lambda p: -scores[p - 1]) if scores[p - 1] > 0
        ][:k]

    @cached_property
    def _statements(self):
        return {k: StatementPages(doc) for k, doc in self.documents.items() if self.roles[k] == "evidence"}

    def search(self, query: str, top_k: int = 5, mode: str = "auto") -> list[dict]:
        """Return named evidence pages, never pages from the governing documents.

        In auto mode use issuer and period cues for filing selection and English
        statement cues for complementary pages. Use collection for lexical ranking.
        """
        if type(top_k) is not int or top_k < 1:
            raise ValueError("top_k must be positive")
        if mode != "auto":
            return [self._ref(p) for p in self._rank(query, top_k, mode)]
        return [self._ref(p) for p in self._route(query, top_k)]

    def _route(self, query: str, top_k: int) -> list[int]:
        """Internal page slots shared by search and the first audit round."""
        ranked = self._rank(query, len(self.refs), "collection")
        candidates = list(dict.fromkeys([self.refs[p - 1][0] for p in ranked] + list(self._statements)))
        routed = route_filings(candidates, query)
        choices = routed[:2] or (candidates[:1] if ranked or len(candidates) == 1 else [])
        selected, continuations = [], []
        for kind in needs(query):
            for name in choices:
                pages = self._statements[name].primary.get(kind, [])
                for i, page in enumerate(pages):
                    (continuations if i else selected).append(self._offsets[name] + page)
        if routed:
            # Mix in global hits after the preferred filing's lexical matches.
            preferred = [p for p in ranked if self.refs[p - 1][0] in choices]
            ranked = preferred[: max(1, top_k - 1)] + ranked[:top_k]
        return list(dict.fromkeys(selected + continuations + ranked[: 2 * top_k]))[:top_k]

    @classmethod
    def load(cls, directory: Path, entries: list[dict]) -> DocumentSet:
        docs, roles = {}, {}
        paths = set()
        root = directory.resolve()
        for entry in entries:
            key = entry["id"]
            path = (root / entry["path"]).resolve()
            if not path.is_relative_to(root) or path.suffix.lower() != ".pdf":
                raise ValueError("Only PDFs inside the manifest directory are allowed")
            if key in docs or path in paths:
                raise ValueError("Duplicate document ID or PDF")
            docs[key] = PdfDocument.from_pdf(path)
            roles[key] = entry["role"]
            paths.add(path)
        return cls(docs, roles)

    def _ref(self, number: int) -> dict:
        key, page = self.refs[number - 1]
        return {"document": key, "page": page}

    def _resolve(self, ref: dict, role: str) -> PdfDocument:
        key, page = ref["document"], ref["page"]
        if self.roles.get(key) != role:
            raise ValueError(f"Expected a {role} document, got {key!r}")
        doc = self.documents[key]
        if type(page) is not int or not 1 <= page <= doc.num_pages:
            raise ValueError(f"Invalid physical page for {key}")
        return doc

    def _rule(self, item: dict) -> tuple[list[dict], str]:
        chain = [item["source"], *item.get("amendments", [])]
        seen = set()
        for i, ref in enumerate(chain):
            doc = self._resolve(ref, "amendment" if i else "rule")
            if i and ref.get("replaces") != chain[i - 1]["document"]:
                return chain, "ambiguous_replacement"
            if ref["document"] in seen:
                return chain, "ambiguous_replacement"
            seen.add(ref["document"])
            text = doc.page_text(ref["page"])
            if not verify_quote(ref["quote"], text)[0] or not _contains(text, ref["quote"]):
                return chain, "unverified_requirement"
        return chain, ""

    def audit(
        self,
        item: dict,
        llm: LLMClient,
        *,
        top_k: int = 3,
        max_rounds: int = 2,
        max_extra_pages: int = 6,
        read_all: bool = False,
    ) -> dict:
        """Apply the last explicitly linked replacement. Only its own checks apply."""
        if type(top_k) is not int or top_k < 1:
            raise ValueError("top_k must be positive")
        chain, issue = self._rule(item)
        result = {
            "id": item["id"],
            "sources": chain,
            "status": "needs_review",
            "stop_reason": issue,
            "checks": [],
            "rounds": [],
            "visual_review": [],
            "read": [],
        }
        if issue:
            return result
        active = chain[-1]
        requirement = active["quote"]
        if read_all:
            initial = list(range(1, len(self.refs) + 1))
        else:
            # Rank all evidence pages under a single IDF distribution. The original
            # rule is never included in the query when a replacement is active.
            initial = self._route(requirement, top_k)
            if not initial:
                initial = list(range(1, min(top_k, len(self.refs)) + 1))
        mandatory = active.get("mandatory", True)
        if type(mandatory) is not bool:
            raise ValueError("mandatory must be a JSON boolean")
        v = audit_item(
            llm,
            self._pages,
            item["id"],
            item.get("title", item["id"]),
            requirement,
            initial,
            mandatory,
            read_all=True,
            constraints=active.get("constraints"),
            checks=active.get("checks"),
            max_rounds=max_rounds,
            max_extra_pages=max_extra_pages,
            index=self._index,
            page_sources=self.refs,
        )
        e = v.meta["evidence"]
        checks = []
        for record in e["checks"]:
            checks.append(
                {
                    **{k: record[k] for k in ("id", "requirement", "status", "reason", "quote", "rule")},
                    "citations": [self._ref(n) for n in record["pages"]],
                }
            )
        rounds = [
            {
                "round": r["round"],
                "read": [self._ref(n) for n in r["pages"]],
                "open_checks": r["missing"],
                "queries": [s["query"] for s in r["searches"]],
            }
            for r in e["rounds"]
        ]
        return dict(
            result,
            active=active["document"],
            status=v.status,
            reason=v.reason,
            checks=checks,
            missing=e["missing"],
            read=[self._ref(n) for n in e["read_pages"]],
            rounds=rounds,
            excerpted=[self._ref(n) for n in e["excerpted_pages"]],
            visual_review=[self._ref(n) for n in e["visual_review_pages"]],
            stop_reason=e["stop_reason"],
        )

    def calculate(self, claim: dict) -> dict:
        """Bind every named operand to exactly one physical page before joint arithmetic."""
        ops = claim["operands"]
        if not ops or not claim.get("formula") or claim.get("claimed_value") is None:
            raise ValueError("Expected operands, formula and claimed_value")
        names = set()
        citations, errors, scoped, pages = [], [], [], []
        for op in ops:
            doc = self._resolve(op, "evidence")
            if not re.fullmatch(r"[A-Za-z_]\w*", op["name"]) or op["name"] in names:
                raise ValueError("Operand names must be distinct identifiers")
            if not str(op.get("row_label") or "").strip():
                raise ValueError("A row label is required for each operand")
            names.add(op["name"])
            bound = verify_operand(op, doc, [op["page"]], strict_scale=True)
            if not bound["verified"]:
                errors.append(bound["error_code"])
            citations.append({**bound, "document": op["document"], "page": op["page"]})
            pages.append(doc.page_text(op["page"]))
            scoped.append({**op, "page": len(pages)})
        if errors:
            return {"id": claim["id"], "verified": False, "operands": citations, "error_codes": errors}
        # Reuse the formula binding and rounding gates only after all pins succeed.
        result = verify_claim(
            PdfDocument.from_pages(pages),
            operands=scoped,
            formula=claim["formula"],
            claimed_value=claim["claimed_value"],
            claimed_unit=claim.get("claimed_unit", ""),
        )
        return {
            "id": claim["id"],
            "operands": citations,
            **{k: result[k] for k in ("verified", "calc_value", "formula", "claimed_value", "error_codes")},
        }


def run_manifest(path: Path, llm: LLMClient | None = None, **budgets: Any) -> dict:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    items, claims = manifest.get("items", []), manifest.get("calculations", [])
    if not items and not claims:
        raise ValueError("Provide at least one item or calculation")
    if items and llm is None:
        raise ValueError("Review document sharing settings and enable --model-audit for text checks")
    docs = DocumentSet.load(path.parent, manifest["documents"])
    return {
        "documents": {d["id"]: d["path"] for d in manifest["documents"]},
        "items": [docs.audit(item, llm, **budgets) for item in items],
        "calculations": [docs.calculate(claim) for claim in claims],
    }
