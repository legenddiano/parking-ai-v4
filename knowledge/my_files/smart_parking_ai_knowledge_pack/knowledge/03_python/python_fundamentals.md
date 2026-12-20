# Python Fundamentals for the Project

Important concepts:
- variables and functions;
- lists and dictionaries;
- exceptions;
- file paths with pathlib;
- JSON persistence;
- threads for background serial reading;
- queues or controlled shared state for GUI communication.

Do not block the Tkinter main thread with long network calls or serial loops. Use a worker thread and send results back to the UI safely.
