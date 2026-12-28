from tutor.config import read_settings


def test_env_file_is_read_as_podman_compose_reads_it(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "from-the-shell")
    monkeypatch.setenv("ONLY_IN_SHELL", "kept")
    path = tmp_path / ".env"
    path.write_text(
        "# A comment\n"
        'LLM_MODEL="gemma4:e4b"\n'
        "SPEECH_PORT=8100 # reachable only from here\n"
        "export OLLAMA_PORT='11435'\n"
        "NO_VALUE\n"
    )
    settings = read_settings(path)
    assert settings["LLM_MODEL"] == "gemma4:e4b"
    assert (settings["SPEECH_PORT"], settings["OLLAMA_PORT"]) == ("8100", "11435")
    assert settings["ONLY_IN_SHELL"] == "kept"
    assert "NO_VALUE" not in settings


def test_missing_env_file(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "from-the-shell")
    assert read_settings(tmp_path / ".env")["LLM_MODEL"] == "from-the-shell"
