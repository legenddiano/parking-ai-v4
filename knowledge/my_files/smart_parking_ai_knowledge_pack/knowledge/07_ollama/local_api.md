# Ollama Local API

The project uses the local Ollama HTTP API.

Current endpoint:
`http://localhost:11434/api/chat`

The Python client sends a model name and a `messages` array.

Local API use is useful for an offline assistant because the request can stay on the same computer after the model has been downloaded.

If the API is unavailable, check that Ollama is installed and its local service is running.
