import os
import subprocess
from pathlib import Path

ENTRYPOINT = Path(__file__).parent.parent / "ollama" / "entrypoint.sh"
OLLAMA = """#!/bin/sh
case "$1" in
  serve) echo $$ > "$STATE/server"; exec /bin/sleep 20 ;;
  list) test -s "$STATE/server" ;;
  show) exit 1 ;;
  pull)
    echo pull >> "$STATE/pulls"
    # The server survives the first failure, but not the second
    test "$(wc -l < "$STATE/pulls")" -lt 2 || kill -9 "$(cat "$STATE/server")"
    exit 1 ;;
esac
"""


def test_container_stops_if_the_server_dies_during_the_download(tmp_path):
    commands = {"ollama": OLLAMA, "sleep": "#!/bin/sh\nexec /bin/sleep 0.1\n"}
    for name, script in commands.items():
        (tmp_path / name).write_text(script)
        (tmp_path / name).chmod(0o755)
    path = f"{tmp_path}:{os.environ['PATH']}"
    result = subprocess.run(
        ["/bin/sh", ENTRYPOINT],
        env={"PATH": path, "STATE": str(tmp_path), "LLM_MODEL": "x"},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 1
    assert result.stdout.count("retrying") == 1
