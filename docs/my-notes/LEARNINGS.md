# What I learned

Reading the agent loop clarified how tool calls and tool results move through messages until the model stops requesting tools or reaches its turn limit.
Skills are stored workflows that agents discover and call through the same tool interface.
The CLI talks to the core directly, while the browser GUI reaches the core through the FastAPI server.
I also learned to reuse the existing speech session and transcription helpers so a wake-word loop does not duplicate the audio stack.
