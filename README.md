# Local language tutor

**Talk your way into a new language, on your own machine.**

Voice conversations with a language tutor in the terminal. Speech recognition,
the tutor's LLM and the voices all run locally, in Podman.

| Part | Model | Runs on |
|---|---|---|
| Speech to text | faster-whisper `large-v3-turbo` | GPU |
| Tutor | `gemma4:e4b` in Ollama | GPU |
| Text to speech | Piper, one voice per language | CPU |

## Requirements

- An NVIDIA GPU. Speech recognition and the LLM both use CUDA.
- About 17 GB of disk space: 8 GB for the container images and 8.4 GB for the models.
- A microphone and speakers.
- Linux, or Windows with WSL2. It does not run natively on Windows, because the
  terminal interface and the audio code need Linux.
- Podman, `podman-compose`, `libpulse0` and [uv](https://docs.astral.sh/uv/).
  uv installs Python 3.12 or newer if it is missing.

It is developed and used on this machine. These are not minimum requirements:

| Part | Used |
|---|---|
| CPU | AMD Ryzen 7 9800X3D (8 cores, 16 threads) |
| RAM | 64 GB, of which WSL gets 30 GB |
| GPU | NVIDIA GeForce RTX 5070 Ti, 16 GB, driver 621.01 |
| Windows | Windows 11 Pro, build 26300 |
| WSL | WSL 2.6.3, WSLg 1.0.71, kernel 6.6.87.2 |
| Linux in WSL | Ubuntu 24.04.3 LTS |
| Tools | Podman 4.9.3, podman-compose 1.0.6, uv 0.13.4 |

With less GPU memory, set a smaller `WHISPER_MODEL` or `LLM_MODEL` in `.env`.

## Install

### Windows (inside WSL)

1. Install the current NVIDIA driver in Windows. Do not install a Linux NVIDIA
   driver inside WSL.
2. In PowerShell as administrator, install Ubuntu:

   ```powershell
   wsl --install -d Ubuntu-24.04
   ```

3. In the Ubuntu terminal, check that `nvidia-smi` shows your GPU, then install
   the tools:

   ```sh
   sudo apt update && sudo apt install podman podman-compose libpulse0 curl
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

4. Open a new terminal and put the project in your Linux home folder, not under
   `/mnt/c`, which is slower.

The microphone and speakers reach Linux through WSLg, which is part of WSL.
`compose.yaml` is already set up for the GPU in WSL.

### Linux

Native Linux is not tested. The commands are for Ubuntu and Debian.

1. Install the NVIDIA driver and the
   [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html),
   then let Podman use the GPU. Repeat this command after a driver update:

   ```sh
   sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml
   ```

2. Install the tools with the commands in step 3 for Windows. Sound needs
   PulseAudio, or PipeWire with `pipewire-pulse`.
3. In `compose.yaml`, for both `speech` and `ollama`, remove the
   `/usr/lib/wsl:/usr/lib/wsl:ro` volume and replace the `/dev/dxg` device:

   ```yaml
   devices:
     - nvidia.com/gpu=all
   ```

## Start

In the project folder, on Linux or in the WSL terminal:

```sh
podman-compose up -d --build   # the first start downloads the models
uv run tutor
```

`podman logs -f local-language-tutor-ollama` shows the progress of the LLM download.
A voice (about 60 MB) is downloaded the first time its language is used.

Stop the containers and free the GPU with `podman-compose down`. The models stay
in volumes. `podman volume prune` or `podman system prune --volumes` deletes them
while the containers are down, and they are then downloaded again.

## Use

- **Profiles**: the app asks who is learning each time it starts. Each person has one
  profile, and no two have the same name. A new profile asks for your name and your
  native language. The native language cannot be changed later, because your words are
  translated into it. Then you choose the first language to learn, and your level in it.
  - **Switch language** chooses which of your languages to practise, or adds one. Each
    has its own level, history, words and statistics.
  - **Profile** shows your statistics in the current language: conversations, how many
    times you spoke, words learned, and how often you used those words correctly. There
    you can also change your name and your level in each language, or delete the profile
    together with all its languages, conversations and words, after you confirm. A new
    level applies to new conversations.
  - **Words by category**, on the profile page, lists the words you learned by
    subject, such as food or travel, each with its results. The LLM chooses the
    category; select a word to change it or to remove the word.
  - **Exit** in the menu, or **q**, goes back to the list of profiles, to choose
    another one or create one. **Exit** or **q** there closes the app.
  - In earlier versions, each language to learn needed its own profile. Profiles with
    the same name and native language become one at the first start. If the native
    languages differ, they stay apart and get the language in their name, such as
    "Anna (English)".
  - Conversations from before profiles existed go to the first profile you create, except
    those in its native language. Its learned words include theirs only if they are
    translated into its native language.
- **New conversation** asks what to talk about:
  - **General conversation**: the tutor leads and picks the subjects.
  - **My own topic or situation**: type a topic, or a short description such as "you
    are a waiter and I want to complain about the soup".
  - **An article from the web**: paste its address. The app downloads the page and
    keeps the text of the article. Only the first 50,000 characters or so are used.
    Pages that need a login or a full browser do not work. Some sites, such
    as Wikipedia, refuse automated readers.
- **Exercises** revise your learned words, all of them or one category. A round has up
  to ten words, starting with those you get wrong most often. Results count in the
  statistics on your profile page. Choose one of:
  - **Translate by typing** or **Translate by speaking**, in either direction.
  - **Fill the gap**: the tutor writes a sentence without the word and shows its
    translation. Type or say the missing word.

  A missing article or accent is not a mistake, but a wrong article is. If your answer
  is not the expected one, the LLM decides whether it is right too. If it is wrong
  about that, or your speech was misheard, **c** counts the answer as correct.
- The **level**, from A1 (beginner) to C2 (proficient), sets which words and grammar
  the tutor uses and how long its replies are. You have one for each
  language, and it stays the same within a conversation.
- **SPACE** starts recording, **SPACE** again stops it. You can speak either of
  your two languages, for example to ask what a word means.
- While the tutor speaks, **SPACE** skips. On your turn, **r** replays and **q**
  returns to the menu.
- **d** on your turn opens the dictionary: type a word or phrase in either
  language to see its meaning and an example, and to hear it. The word
  joins your words to revise. **Dictionary** in the menu does the same without a
  conversation, and saves nothing.
- **w** opens and closes the word list on the right: your words to revise, and the
  useful words in the tutor's last three turns, with translations.
- **t** shows a translation under each sentence of the tutor. Both settings are
  remembered.
- **↑ ↓** and **Page Up / Page Down** scroll the conversation.
- **Words to revise** are kept for each conversation: words you looked up, asked
  about or were corrected on. You see them when you leave the conversation, once the
  LLM has collected the last ones (**SPACE** skips that), and later with **s** in
  Conversation history. There, **x** marks the selected word for removal, and **x** again keeps it. Marked words are removed when you close the page, also from
  your learned words, unless another conversation still has them on its list.
- **Learned words**: the useful words in the tutor's replies and all words to revise
  join the vocabulary of your profile, once each. The LLM picks the useful words in
  the background, also while the word list is closed. Every sentence you say in the language you are learning is then an
  exercise for the learned words in it: correct if you used the word well, failed if
  the tutor had to correct it or its article. Only the saved form of a word counts, so
  "gatos" is not an exercise for "el gato". Questions about a word do not count.
- Corrections and explanations are shown in yellow above the tutor's reply, in
  your native language, with examples in cyan italics. They are not read
  aloud: only the reply is.
- **Conversation history** shows past conversations and lets you continue them. Each
  has a short title in your native language, made by the LLM when you leave the
  conversation. Conversations without one, for example from an earlier version, get
  it while the history is open.

Conversations are stored in `~/.local/share/local-language-tutor/history.db`, as text
only.

English, Polish and Spanish are tested. The other languages in the menu are not.
The tutor is a small model, so some of its grammar
explanations and dictionary entries will be wrong.

## Change something

- **Models and ports:** edit `.env`, then run `podman-compose up -d`. Do not also set
  them in your shell: the tutor and podman-compose 1.0.6 prefer `.env`, but newer
  versions of podman-compose prefer the shell. The previous model stays on disk.
  Remove an LLM with
  `podman exec local-language-tutor-ollama ollama rm <model>`.
- **Tutor's instructions:** `tutor/prompts.py`
- **Levels:** `tutor/levels.py`
- **Profiles, and switching languages:** `tutor/profiles.py`
- **Statistics and learned words:** `tutor/progress.py`
- **Categories of words:** `tutor/categories.py`
- **Exercises:** `tutor/exercises.py`, and their screens in `tutor/practice.py`
- **Reading articles:** `tutor/article.py`
- **Titles of conversations:** `tutor/titles.py`
- **Dictionary's instructions:** `tutor/dictionary.py`
- **Translations and choice of words:** `tutor/vocabulary.py`
- **Languages and voices:** `tutor/languages.py`
- **Colours:** `THEME` in `tutor/ui.py`

## If something does not work

- **No speech heard (WSL):** in Windows, open Settings > Privacy & security > Microphone
  and allow desktop apps to use it. If the sound devices are missing, run
  `wsl --shutdown` in Windows and start again.
- **A service is not reachable:** see `podman logs local-language-tutor-speech` or
  `podman logs local-language-tutor-ollama`.
- **`/dev/dxg` or `/usr/lib/wsl` is missing:** the GPU settings in `compose.yaml`
  are for WSL. On native Linux, change them as described in [Linux](#linux).

Tests: `uv run pytest`

## License

The code in this repository is licensed under [Apache 2.0](LICENSE).

The models and third-party software are not included. They are downloaded when
you build and run the project, and have their own licenses:

- **Piper** (`piper-tts`), used by the speech service, is GPL-3.0-or-later. If you
  distribute a built speech image, the GPL applies to it.
- **Piper voices** each have their own license, given in the voice's `MODEL_CARD` in
  [piper-voices](https://huggingface.co/rhasspy/piper-voices). The datasets of the
  default **English** (`hfc_female`) and **Turkish** (`dfki`) voices are
  CC BY-NC-SA 4.0, which does not allow commercial use. The license of the
  **Russian** (`irina`) dataset is unknown.
- **Whisper and the LLM**: see the terms of the models you set in `.env`.
