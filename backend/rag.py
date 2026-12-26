"""FurCast RAG pipeline (Task 2c).

Answers questions from the knowledge-base documents in furcast/docs and cites the sources.

Steps:
  1. Preprocess:  read every PDF page by page and clean the text
  2. Chunk:       split each page into overlapping passages (DocumentSplitter)
  3. Embed:       turn each passage into a vector with all-MiniLM-L6-v2
  4. Store:       save the passages and vectors in MongoDB (or in memory)
  5. Retrieve:    find the passages most similar to the question
  6. Generate:    Gemini answers using only those passages and cites them

Vector database:
  - If the MONGO_CONNECTION_STRING environment variable is set, MongoDB is used.
  - Otherwise an InMemoryDocumentStore is used.
"""

import logging
import os
import re
import unicodedata
from pathlib import Path

os.environ.setdefault("HAYSTACK_TELEMETRY_ENABLED", "False")   # do not send usage statistics

from pypdf import PdfReader
from haystack import Document, Pipeline
from haystack.components.builders import ChatPromptBuilder
from haystack.components.generators.chat import FallbackChatGenerator
from haystack.components.preprocessors import DocumentSplitter
from haystack.components.retrievers import InMemoryEmbeddingRetriever
from haystack.components.writers import DocumentWriter
from haystack.dataclasses import ChatMessage
from haystack.document_stores.in_memory import InMemoryDocumentStore
from haystack.document_stores.types import DuplicatePolicy
from haystack_integrations.components.embedders.sentence_transformers import (
    SentenceTransformersDocumentEmbedder,
    SentenceTransformersTextEmbedder,
)
from haystack_integrations.components.generators.google_genai import GoogleGenAIChatGenerator

logging.getLogger("haystack").setLevel(logging.ERROR)  # hide "model failed, trying next" warnings
logging.getLogger("pypdf").setLevel(logging.ERROR)     # hide harmless warnings about damaged PDF objects

# ------------------------------------------------------------------ settings
DOCS_DIR = Path(os.getenv("DOCS_DIR", Path(__file__).resolve().parent.parent / "docs"))
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"   # 384-dimensional vectors
GEMINI_MODELS = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]
CHUNK_WORDS = 150      # all-MiniLM-L6-v2 reads at most ~256 tokens (about 190 words)
CHUNK_OVERLAP = 30     # words shared by neighbouring chunks, so no sentence is lost at a boundary
TOP_K = 5              # number of passages given to Gemini

MONGO_DB = "furcast"
MONGO_COLLECTION = "knowledge_base"
VECTOR_INDEX = "vector_index"
TEXT_INDEX = "text_index"


# ------------------------------------------------------------------ 1. preprocessing
# Lines added by "Print to PDF" on saved web pages, and other noise
_NOISE_PATTERNS = [
    re.compile(r"^\d{1,2}/\d{1,2}/\d{2,4},\s*\d{1,2}:\d{2}\s*(AM|PM)", re.I),  # 12/25/26, 5:28 PM ...
    re.compile(r"^https?://\S+$", re.I),                                       # printed page URL
    re.compile(r"^\d+\s*/\s*\d+$"),                                            # page counter "1/5"
    re.compile(r"^(page\s*)?\d+$", re.I),                                      # bare page numbers
]


def clean_text(text: str) -> str:
    """Remove print headers, URLs, page numbers and extra spaces from one page of text."""
    text = unicodedata.normalize("NFKC", text)          # ligatures such as "ﬁ" become "fi"
    text = text.replace("\u00ad", "")                  # soft hyphens
    text = re.sub(r"(?<=[a-z])1(?=[a-z])", "ti", text) # one PDF encodes the letters "ti" as "1" (edi1on -> edition)
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)       # join words broken across lines
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if not line or any(p.search(line) for p in _NOISE_PATTERNS):
            continue
        lines.append(line)
    text = " ".join(lines)
    # the same noise can also appear in the middle of a line
    text = re.sub(r"https?://\S+(\s+\d+\s*/\s*\d+\b)?", " ", text)                  # URL + page counter
    text = re.sub(r"\d{1,2}/\d{1,2}/\d{2,4},\s*\d{1,2}:\d{2}\s*(AM|PM)", " ", text, flags=re.I)  # print date
    return re.sub(r"\s+", " ", text).strip()


def load_documents(docs_dir: Path = DOCS_DIR) -> list[Document]:
    """Read every PDF in /docs dir. One Document per page, with the file name and page number."""
    documents = []
    for pdf in sorted(docs_dir.glob("*.pdf")):
        reader = PdfReader(pdf)
        for page_number, page in enumerate(reader.pages, start=1):
            text = clean_text(page.extract_text() or "")
            if len(text.split()) < 20:      # skip empty pages, covers and menu-only pages
                continue
            documents.append(Document(content=text, meta={"source": pdf.stem, "page": page_number}))
    return documents


def chunk_documents(documents: list[Document]) -> list[Document]:
    """2. Split pages into overlapping passages of about CHUNK_WORDS words."""
    splitter = DocumentSplitter(split_by="word", split_length=CHUNK_WORDS, split_overlap=CHUNK_OVERLAP)
    return splitter.run(documents=documents)["documents"]


# ------------------------------------------------------------------ 4. vector database
def using_mongodb() -> bool:
    return bool(os.getenv("MONGO_CONNECTION_STRING"))


def create_document_store():
    """MongoDB when MONGO_CONNECTION_STRING is set, otherwise an in-memory store."""
    if not using_mongodb():
        return InMemoryDocumentStore(embedding_similarity_function="cosine")

    from haystack_integrations.document_stores.mongodb_atlas import MongoDBAtlasDocumentStore
    _create_mongo_indexes()
    return MongoDBAtlasDocumentStore(
        database_name=MONGO_DB,
        collection_name=MONGO_COLLECTION,
        vector_search_index=VECTOR_INDEX,
        full_text_search_index=TEXT_INDEX,
    )


def _create_mongo_indexes():
    """Create the MongoDB collection and its vector and text search indexes, if they do not exist yet."""
    import time
    from pymongo import MongoClient
    from pymongo.operations import SearchIndexModel

    client = MongoClient(os.environ["MONGO_CONNECTION_STRING"])
    db = client[MONGO_DB]
    if MONGO_COLLECTION not in db.list_collection_names():
        db.create_collection(MONGO_COLLECTION)
    collection = db[MONGO_COLLECTION]

    existing = {index["name"] for index in collection.list_search_indexes()}
    if VECTOR_INDEX not in existing:
        collection.create_search_index(SearchIndexModel(
            name=VECTOR_INDEX,
            type="vectorSearch",
            definition={"fields": [
                {"type": "vector", "path": "embedding", "numDimensions": 384, "similarity": "cosine"},
            ]},
        ))
    if TEXT_INDEX not in existing:
        collection.create_search_index(SearchIndexModel(
            name=TEXT_INDEX,
            type="search",
            definition={"mappings": {"dynamic": False, "fields": {"content": {"type": "string"}}}},
        ))
    # wait until the indexes are ready (usually a few seconds)
    for _ in range(60):
        indexes = list(collection.list_search_indexes())
        if indexes and all(index.get("queryable") for index in indexes):
            break
        time.sleep(2)


def create_retriever(document_store):
    if using_mongodb():
        from haystack_integrations.components.retrievers.mongodb_atlas import MongoDBAtlasEmbeddingRetriever
        return MongoDBAtlasEmbeddingRetriever(document_store=document_store, top_k=TOP_K)
    return InMemoryEmbeddingRetriever(document_store=document_store, top_k=TOP_K)


# ------------------------------------------------------------------ 3. indexing pipeline
def index_documents(document_store, force: bool = False) -> int:
    """Preprocess, chunk, embed and store the documents. Skipped if the store already has documents."""
    if document_store.count_documents() > 0 and not force:
        return document_store.count_documents()

    chunks = chunk_documents(load_documents())
    indexing = Pipeline()
    indexing.add_component("embedder", SentenceTransformersDocumentEmbedder(
        model=EMBEDDING_MODEL, progress_bar=False, meta_fields_to_embed=["source"]))
    indexing.add_component("writer", DocumentWriter(document_store=document_store,
                                                    policy=DuplicatePolicy.OVERWRITE))
    indexing.connect("embedder.documents", "writer.documents")
    indexing.run({"embedder": {"documents": chunks}})
    return document_store.count_documents()


# ------------------------------------------------------------------ 5 + 6. query pipeline
SYSTEM_PROMPT = (
    "You are FurCast, an assistant for animal shelter staff. "
    "Answer the question using only the context passages. "
    "After every fact, cite its passage in the form (Source: <source>, p. <page>). "
    "If the answer is not in the context, reply exactly: "
    "\"I don't know based on the available documents.\""
)

USER_TEMPLATE = """Context passages:
{% for doc in documents %}
[{{ loop.index }}] Source: {{ doc.meta.source }}, p. {{ doc.meta.page }}
{{ doc.content }}
{% endfor %}

Question: {{ question }}
Answer:"""


def create_llm():
    """Gemini with backup models. The key is read from the GOOGLE_API_KEY environment variable."""
    return FallbackChatGenerator(chat_generators=[
        GoogleGenAIChatGenerator(model=m, generation_kwargs={"temperature": 0}, timeout=60)
        for m in GEMINI_MODELS
    ])


def build_search_pipeline(document_store) -> Pipeline:
    """Step 5 only: find the passages most similar to a query, without calling Gemini (used by the agent)."""
    search = Pipeline()
    search.add_component("text_embedder", SentenceTransformersTextEmbedder(model=EMBEDDING_MODEL, progress_bar=False))
    search.add_component("retriever", create_retriever(document_store))
    search.connect("text_embedder.embedding", "retriever.query_embedding")
    return search


def build_rag_pipeline(document_store) -> Pipeline:
    template = [ChatMessage.from_system(SYSTEM_PROMPT), ChatMessage.from_user(USER_TEMPLATE)]
    rag = Pipeline()
    rag.add_component("text_embedder", SentenceTransformersTextEmbedder(model=EMBEDDING_MODEL, progress_bar=False))
    rag.add_component("retriever", create_retriever(document_store))
    rag.add_component("prompt_builder", ChatPromptBuilder(template=template, required_variables=["question", "documents"]))
    rag.add_component("llm", create_llm())
    rag.connect("text_embedder.embedding", "retriever.query_embedding")
    rag.connect("retriever.documents", "prompt_builder.documents")
    rag.connect("prompt_builder.prompt", "llm.messages")
    return rag


class KnowledgeBase:
    """Loads the document store once and answers questions."""

    def __init__(self):
        self.document_store = create_document_store()
        self.chunk_count = index_documents(self.document_store)
        self.pipeline = build_rag_pipeline(self.document_store)
        self.search_pipeline = build_search_pipeline(self.document_store)

    def ask(self, question: str) -> dict:
        result = self.pipeline.run(
            {"text_embedder": {"text": question}, "prompt_builder": {"question": question}},
            include_outputs_from={"retriever"},
        )
        documents = result["retriever"]["documents"]
        return {
            "question": question,
            "answer": result["llm"]["replies"][0].text,
            "sources": [
                {
                    "source": d.meta.get("source"),
                    "page": d.meta.get("page"),
                    "score": round(float(d.score), 3) if d.score is not None else None,
                    "excerpt": d.content[:300],
                }
                for d in documents
            ],
        }

    def search(self, query: str) -> list[dict]:
        """Return the passages most similar to the query, without generating an answer (used by the agent)."""
        documents = self.search_pipeline.run({"text_embedder": {"text": query}})["retriever"]["documents"]
        return [{"source": d.meta.get("source"), "page": d.meta.get("page"), "content": d.content}
                for d in documents]


if __name__ == "__main__":
    # Quick test: python rag.py "your question"
    import sys
    kb = KnowledgeBase()
    print(f"Chunks in the store: {kb.chunk_count}")
    q = " ".join(sys.argv[1:]) or "How often should puppies be dewormed?"
    out = kb.ask(q)
    print("\nAnswer:\n" + out["answer"] + "\n\nSources:")
    for s in out["sources"]:
        print(f"- {s['source']}, p. {s['page']} (score {s['score']})")