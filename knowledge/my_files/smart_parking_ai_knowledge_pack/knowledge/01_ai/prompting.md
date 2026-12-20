# Prompt Design

A strong technical prompt contains:
- role;
- task;
- relevant context;
- constraints;
- expected output format.

For Smart Parking AI, avoid sending the entire knowledge base every time. Retrieve relevant chunks first.

Good pattern:
SYSTEM = behavior + project rules
CONTEXT = selected evidence
USER = current question

The model should answer the user's question, not recite the context.
