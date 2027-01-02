# Local language tutor

**Talk your way into a new language, on your own machine.**

Voice conversations with a language tutor in your web browser. Speech recognition,
the tutor's LLM and the voices all run locally, in Podman.

| Part | Model | Runs on |
|---|---|---|
| Speech to text | faster-whisper `large-v3-turbo` | GPU |
| Tutor | `gemma4:e4b` in Ollama | GPU |
| Text to speech | Piper, one voice per language | CPU |

## Requirements

- Windows 10 or 11 with an NVIDIA GPU. Speech recognition and the LLM both use CUDA.
- About 17 GB of disk space for the container images and the models.
- A microphone and speakers, and a current browser such as Edge, Chrome or Firefox.

Nothing else has to be installed: Python and all libraries are in the containers.
With less GPU memory than about 16 GB, set a smaller `WHISPER_MODEL` or `LLM_MODEL`
in `.env`.

## Install

1. Install the current NVIDIA driver in Windows.
2. Install [Podman Desktop](https://podman-desktop.io/). Let it set up Podman, and
   create and start a Podman machine with the WSL provider.
3. In Podman Desktop, set up **Compose** (under **Settings > Resources**).
4. Copy this project to a folder on your computer.

To check that containers can use the GPU, run this in PowerShell. It lists your GPU:

```powershell
podman run --rm --device /dev/dxg -v /usr/lib/wsl:/usr/lib/wsl:ro -e LD_LIBRARY_PATH=/usr/lib/wsl/lib docker.io/library/ubuntu:24.04 /usr/lib/wsl/lib/nvidia-smi
```

## Start

In PowerShell, in the project folder:

```powershell
podman compose up -d --build   # the first start downloads the models
```

Then open <http://localhost:8080>. Use `localhost`: browsers give a page the
microphone only there or over HTTPS. Allow the microphone when the browser asks.

The logs of the container `local-language-tutor-ollama` in Podman Desktop show the
progress of the LLM download. A voice (about 60 MB) is downloaded the first time
its language is used.

Stop the containers and free the GPU with `podman compose down`. The history and the
models stay in volumes. **`podman volume prune` or `podman system prune --volumes`
deletes them while the containers are down, including your conversations and words.**

The app is reachable only from this computer. It has no passwords: anyone who can
use the computer can open every profile.

### Linux

Native Linux is not tested. Install the NVIDIA driver and the
[NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html),
and generate its CDI file. In `compose.yaml`, for both `speech` and `ollama`, remove
the `/usr/lib/wsl:/usr/lib/wsl:ro` volume and replace the `/dev/dxg` device with
`nvidia.com/gpu=all`.

## Use

The mouse works everywhere, and so does the keyboard alone: **↑ ↓** move between the
choices, **Enter** selects and **Esc** goes back. In a conversation, **↑ ↓** scroll
and **← →** move between the buttons. The bottom of the page lists the keys that
work at that moment.

- **Profiles**: the page asks who is learning each time it is opened. Each person has
  one profile, and no two have the same name. A new profile asks for your native
  language and your name. The native language cannot be changed later, because your
  words are translated into it. Then you choose the first language to learn, and your
  level in it.
  - The tiles at the top of the home page show the languages you are learning, with
    your level in each. The outlined one is in use: select another to switch, or **+**
    to add a language. Each has its own level, history, words and statistics.
  - **Profile** has these sections:
    - **Name**, to change it.
    - **Proficiency**, your level in each language. A new level applies to new
      conversations.
    - **Statistics** in the current language: conversations, how many times you spoke,
      words learned, and how often you used those words correctly.
    - **Vocabulary**, with your words by category.
    - **Danger zone**, to delete the profile together with all its languages,
      conversations and words, after you confirm.
  - **Words by category**, on the profile page, lists the words you learned by
    subject, such as food or travel, each with its results. The LLM chooses the
    category; you can change it or remove the word.
  - **Back** on the home page goes to the list of profiles.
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
  - **Translate**, in either direction.
  - **Fill the gap**: the tutor writes a sentence without the word and shows its
    translation. Give the missing word.

  In both, type your answer and press **Enter**, or press **Space** while the answer
  box is empty and say it. **Space** again stops the recording.

  A missing article or accent is not a mistake, but a wrong article is. If your answer
  is not the expected one, the LLM decides whether it is right too. If it is wrong
  about that, or your speech was misheard, **Count as correct** (**c**) does that.
- The **level**, from A1 (beginner) to C2 (proficient), sets which words and grammar
  the tutor uses and how long its replies are. You have one for each
  language, and it stays the same within a conversation.
- **Space** starts recording, **Space** again stops it. You can speak either of
  your two languages, for example to ask what a word means. Every action also has a
  button.
- While the tutor speaks, **Space** skips. On your turn, **r** replays and **q**
  finishes the conversation.
- **d** on your turn opens the dictionary: type a word or phrase in either
  language to see its meaning and an example, and to hear it. The word
  joins your words to revise. **Dictionary** in the menu does the same without a
  conversation, and saves nothing.
- **w** shows and hides the word list on the right: your words to revise, and the
  useful words in the tutor's last three turns, with translations.
- **t** shows a translation under each sentence of the tutor. The browser remembers
  both settings.
- **Words to revise** are kept for each conversation: words you looked up, asked
  about or were corrected on. You see them when you finish the conversation, once the
  LLM has collected the last ones (**Skip** does not wait), and later with **Words to
  revise** in Conversation history. Words you mark with **Remove** are removed when
  you close the page, also from your learned words, unless another conversation still
  has them on its list.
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
  has a short title in your native language, made by the LLM when you finish the
  conversation. Conversations without one, for example because you closed the tab,
  get it while the history is open.

Conversations are stored as text only, in the volume `language-tutor_data`.
Recordings are not kept. The history of the earlier terminal version is not imported.

English, Polish and Spanish are tested. The other languages in the menu are not.
The tutor is a small model, so some of its grammar
explanations and dictionary entries will be wrong.

## Change something

- **Models and port:** edit `.env`, then run `podman compose up -d`. A variable of
  the same name in your shell wins over `.env`. The previous model stays on disk.
  Remove an LLM with
  `podman exec local-language-tutor-ollama ollama rm <model>`.
- **Tutor's instructions:** `tutor/prompts.py`
- **Levels:** `tutor/levels.py`
- **Web pages:** `tutor/static/`. **API:** `tutor/web.py`
- **Turns of a conversation and background work:** `tutor/tutoring.py`
- **Statistics and learned words:** `tutor/progress.py`
- **Categories of words:** `tutor/categories.py`
- **Exercises:** `tutor/exercises.py` and `tutor/practice.py`
- **Reading articles:** `tutor/article.py`
- **Titles of conversations:** `tutor/titles.py`
- **Dictionary's instructions:** `tutor/dictionary.py`
- **Translations and choice of words:** `tutor/vocabulary.py`
- **Languages and voices:** `tutor/languages.py`
- **Colours:** the top of `tutor/static/style.css`

After a change, run `podman compose up -d --build`.

## If something does not work

- **No speech heard:** allow the microphone for the page in the browser, and in
  Windows under Settings > Privacy & security > Microphone.
- **No sound:** press **Replay**. Some browsers block sound until you have clicked
  on the page.
- **A service is not reachable:** see the logs of the containers in Podman Desktop.
- **Port 8080 is taken:** change `APP_PORT` in `.env`.
- **`/dev/dxg` or `/usr/lib/wsl` is missing:** the Podman machine must use WSL, not
  Hyper-V.

Tests, for development: `uv run pytest`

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
