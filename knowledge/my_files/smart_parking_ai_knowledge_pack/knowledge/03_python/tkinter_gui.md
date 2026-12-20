# Tkinter GUI Rules

Keep the UI responsive.

Recommended separation:
- UI layer: widgets and events;
- Arduino layer: serial connection and parsing;
- AI layer: Ollama requests;
- knowledge layer: indexing and retrieval;
- memory layer: conversation persistence.

Never put a long Ollama request directly inside a button callback without a worker thread.
