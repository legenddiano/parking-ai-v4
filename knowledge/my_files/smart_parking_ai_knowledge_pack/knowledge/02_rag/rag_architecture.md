# Local RAG Architecture

Smart Parking architecture:
Arduino -> USB Serial -> Python -> telemetry parser -> retrieval -> Ollama local model -> Persian response.

RAG stages:
1. ingest files;
2. normalize text;
3. split into chunks;
4. index/search chunks;
5. retrieve top relevant chunks;
6. build a compact context;
7. ask the model;
8. optionally show source filenames.

The current project can start with lexical retrieval. A later upgrade can use embeddings/vector search.
