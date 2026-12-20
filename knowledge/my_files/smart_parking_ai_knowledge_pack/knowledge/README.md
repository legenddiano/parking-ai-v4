# Smart Parking AI Knowledge Pack

This is an original, project-local knowledge pack for the Smart Parking AI assistant.

## Install
Copy the `knowledge` folder beside `ai_parking.py`.

Recommended structure:
`SmartParking/ai_parking.py`
`SmartParking/smart_parking_memory.json`
`SmartParking/knowledge/...`

Put personal documents in `knowledge/my_files/` and use the app's knowledge refresh button.

## Important
This pack is reference material. It does not retrain the local model. The application should retrieve relevant chunks and place them into the model context.

## Current project assumptions
Arduino serial: COM11 at 9600 baud.
Model: qwen2.5:3b.
Ollama endpoint: http://localhost:11434/api/chat.

Verify hardware-specific assumptions if the wiring or firmware changes.
