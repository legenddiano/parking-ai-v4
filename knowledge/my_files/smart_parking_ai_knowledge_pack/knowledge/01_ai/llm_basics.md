# LLM Basics

A language model predicts useful text from context. It does not automatically know the current state of an Arduino.

Three layers are different:
- Model knowledge: knowledge encoded in model parameters.
- Instructions: rules for behavior and output style.
- Retrieval: external project documents inserted into the prompt at question time.

Adding documents to a local RAG system does not retrain the model. It gives the model relevant evidence while answering.
