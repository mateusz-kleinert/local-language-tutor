#!/bin/sh
# Start Ollama and download the configured model if it is missing.
ollama serve &
server=$!
trap 'kill "$server"' TERM INT

until ollama list >/dev/null 2>&1; do
  kill -0 "$server" 2>/dev/null || exit 1
  sleep 1
done

if ! ollama show "$LLM_MODEL" >/dev/null 2>&1; then
  echo "Downloading $LLM_MODEL"
  until ollama pull "$LLM_MODEL"; do
    kill -0 "$server" 2>/dev/null || exit 1
    echo "Download failed, retrying in 10 seconds"
    sleep 10
  done
fi
echo "$LLM_MODEL is ready"

wait "$server"
