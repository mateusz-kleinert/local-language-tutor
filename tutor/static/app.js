"use strict";

// Helpers. Text from the server is only ever set as text, never as HTML.

const $ = (id) => document.getElementById(id);

function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== undefined) node[key] = value;
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

const button = (label, onclick, props = {}) =>
  h("button", { type: "button", textContent: label, onclick, ...props });

async function api(path, { method = "GET", body, raw } = {}) {
  const options = { method };
  if (raw) options.body = raw;
  else if (body !== undefined) {
    options.body = JSON.stringify(body);
    options.headers = { "Content-Type": "application/json" };
  }
  let response;
  try {
    response = await fetch(`/api/${path}`, options);
  } catch {
    throw new Error("The app is not reachable. Check in Podman Desktop that it is running.");
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    const detail = typeof data.detail === "string" ? data.detail : response.statusText;
    throw Object.assign(new Error(detail), { status: response.status });
  }
  return response.headers.get("content-type")?.startsWith("audio/")
    ? response.blob()
    : response.json();
}

const post = (path, body) => api(path, { method: "POST", body });

// The screen. Each view gets a number, so that late answers do not touch the next one.

let current = 0;
let keys = {}; // Shortcuts of the view: key -> { label, run }
let scrolling = false; // Whether up and down scroll the view instead of moving
let cleanup = null;
let meta = null;
let profile = null;

/** A shortcut. A label that is a function returns "" while the key does nothing. */
function bind(key, label, run) {
  keys[key] = { label: typeof label === "function" ? label : () => label, run };
}

const heading = (language, level) => `${profile.name} - ${meta.languages[language]} (${level})`;

function show(title, { back = null, backLabel = "← Back", onLeave = null, scrolls = false } = {}) {
  cleanup?.();
  cleanup = onLeave;
  stopSound();
  cancelRecording();
  current += 1;
  keys = {};
  scrolling = scrolls;
  $("title").textContent = profile?.learning
    ? heading(profile.learning, profile.level) : "Local language tutor";
  $("nav").replaceChildren();
  if (back) {
    $("nav").append(button(backLabel, back, { className: "back" }));
    bind("Escape", backLabel.replace(/^\W+/, ""), back);
    bind("q", "", back);
  }
  const subtitle = h("h2", { className: "page-title", textContent: title });
  $("main").replaceChildren(subtitle);
  $("main").scrollTop = 0;
  $("controls").replaceChildren();
  $("panel").hidden = true;
  lastFocused = "";
  scheduleRefresh();
  const view = current;
  return {
    alive: () => view === current,
    title: (text) => view === current && (subtitle.textContent = text),
    add(...nodes) {
      if (view !== current) return;
      $("main").append(...nodes.flat().filter(Boolean));
    },
    scroll: () => ($("main").scrollTop = $("main").scrollHeight),
  };
}

/** Run an action and show its problem, if any, in the current view. */
async function attempt(action) {
  const view = current;
  try {
    await action();
  } catch (error) {
    if (view !== current) return;
    $("main").append(h("p", { className: "error", textContent: error.message }));
    $("main").scrollTop = $("main").scrollHeight;
  }
}

function menu(items) {
  return h("div", { className: "menu" }, items.filter(Boolean).map(([label, action, props]) =>
    button(label, () => attempt(action), props)));
}

function textForm(placeholder, submit, { value = "", label = "OK", busy = "", focus = true, maxLength = 2000 } = {}) {
  const input = h("input", { placeholder, value, autocomplete: "off", maxLength });
  const send = h("button", { textContent: label, className: "primary" });
  const status = h("p", { className: "muted" });
  const form = h("form", {
    onsubmit: (event) => {
      event.preventDefault();
      if (send.disabled) return;
      send.disabled = true;
      status.textContent = busy;
      attempt(() => submit(input.value.trim(), input)).finally(() => {
        send.disabled = false;
        status.textContent = "";
      });
    },
  }, input, send, status);
  if (focus) setTimeout(() => input.focus());
  return form;
}

// Keyboard: arrows move, Enter selects, and the keys of the view are listed at the bottom.

let lastFocused = ""; // The text of the footer button that had the focus
let refreshing = false;
let swallowSpace = false;

const ARROWS = { ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1 };

const focusable = () => [...document.querySelectorAll("#nav button, #main button, #main input, #main select, #controls button")]
  .filter((node) => !node.disabled && node.getClientRects().length);

function moveFocus(step) {
  const nodes = focusable();
  if (!nodes.length) return;
  const at = nodes.indexOf(document.activeElement);
  const next = nodes[at < 0 ? (step > 0 ? 0 : nodes.length - 1) : (at + step + nodes.length) % nodes.length];
  next.focus();
  // At the first one, show also what is above it.
  if (next === nodes.find((node) => $("main").contains(node))) $("main").scrollTop = 0;
  next.scrollIntoView({ block: "nearest" });
}

/** Give the focus to the likely choice when the view has none. */
function restoreFocus() {
  if (document.activeElement && document.activeElement !== document.body) return;
  const nodes = focusable();
  const find = (selector) => nodes.find((node) => node.matches(selector));
  const again = lastFocused && nodes.find((node) => $("controls").contains(node) && node.textContent === lastFocused);
  // With buttons at the bottom, nothing else is taken while they wait.
  const first = () => ($("controls").childElementCount
    ? null : find("#main .menu button") || find("#main input, #main select, #main button"));
  const target = again || find("#main .menu button.primary") || find("#controls button.primary") || first();
  target?.focus({ preventScroll: true });
}

function drawHints() {
  const focused = document.activeElement;
  const typing = focused?.matches("input");
  const hints = [];
  if (typing) {
    hints.push(["Enter", "Submit"], ["↑↓", "Move"]);
    if (focused.onSpace && !focused.value) hints.push(["Space", "Speak"]);
    if (focused.form?.dismiss) hints.push(["Esc", "Close"]);
  }
  else {
    if (scrolling) hints.push(["↑↓", "Scroll"], ["←→", "Move"]);
    else if (focusable().length > 1) hints.push(["↑↓", "Move"]);
    if (focused?.matches("select")) hints.push(["Enter", "Open the list"]);
    else if (focused?.matches("button")) hints.push(["Enter", "Select"]);
  }
  const names = { " ": "Space", Escape: "Esc" };
  for (const [key, { label }] of Object.entries(keys)) {
    const text = label();
    // While typing, letters and Space are text.
    if (!text || (typing && (key !== "Escape" || focused.form?.dismiss))) continue;
    if (key === "Enter" && focused?.matches("button, select")) continue;
    hints.push([names[key] || key, text]);
  }
  $("hints").replaceChildren(...hints.map(([key, text]) =>
    h("span", {}, h("kbd", { textContent: key }), ` ${text}`)));
}

function scheduleRefresh() {
  if (refreshing) return;
  refreshing = true;
  setTimeout(() => {
    refreshing = false;
    restoreFocus();
    drawHints();
  });
}

const observer = new MutationObserver(scheduleRefresh);
for (const id of ["nav", "main", "controls"]) {
  observer.observe($(id), { childList: true, subtree: true, attributes: true, attributeFilter: ["disabled"] });
}
document.addEventListener("focusin", (event) => {
  lastFocused = $("controls").contains(event.target) ? event.target.textContent : "";
  scheduleRefresh();
});
document.addEventListener("focusout", () => setTimeout(drawHints));
document.addEventListener("input", drawHints);

document.addEventListener("keydown", (event) => {
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  const { target, key } = event;
  if (event.repeat && !(key in ARROWS)) {
    if (key === "Enter") event.preventDefault(); // Holding it must not select twice
    return;
  }
  const typing = target.matches("input, textarea");
  if (key in ARROWS) {
    const vertical = key === "ArrowUp" || key === "ArrowDown";
    if (typing && !vertical) return;
    event.preventDefault();
    if (scrolling && vertical && !typing) $("main").scrollBy({ top: ARROWS[key] * 80 });
    else moveFocus(ARROWS[key]);
    return;
  }
  if (typing) {
    if (key === " " && target.onSpace && !target.value) {
      event.preventDefault();
      swallowSpace = true;
      target.onSpace();
      return;
    }
    if (key !== "Escape") return;
    event.preventDefault();
    if (target.form?.dismiss) target.form.dismiss();
    else keys.Escape?.run();
    return;
  }
  if (target.matches("select") && key === "Enter") {
    event.preventDefault();
    target.showPicker?.();
    return;
  }
  // Enter presses the focused button. So does Space, unless the view uses it.
  if (target.matches("button") && (key === "Enter" || (key === " " && !keys[" "]))) return;
  const shortcut = keys[key.length === 1 ? key.toLowerCase() : key];
  if (shortcut) {
    event.preventDefault();
    swallowSpace = key === " ";
    shortcut.run();
    scheduleRefresh();
  }
});
document.addEventListener("keyup", (event) => {
  if (event.key === " " && swallowSpace) event.preventDefault();
  if (event.key === " ") swallowSpace = false;
});

// Sound

let playing = null;

function stopSound() {
  if (!playing) return;
  const { audio, done, url } = playing;
  playing = null;
  audio?.pause();
  if (url) URL.revokeObjectURL(url);
  done();
}

/** Say a text. Resolves when it has been said or skipped. */
function say(text, language) {
  stopSound();
  return new Promise((resolve, reject) => {
    const sound = { done: resolve };
    playing = sound;
    post("speak", { text, language }).then(async (blob) => {
      if (playing !== sound) return;
      sound.url = URL.createObjectURL(blob);
      sound.audio = new Audio(sound.url);
      sound.audio.onended = stopSound;
      await sound.audio.play();
    }).catch((error) => {
      if (playing !== sound) return;
      stopSound();
      reject(error.name === "NotAllowedError"
        ? new Error("The browser blocked the sound. Press Replay.") : error);
    });
  });
}

let recording = null;

/** Start the microphone. stop() resolves to the recording, or to null if cancelled. */
async function record() {
  if (!navigator.mediaDevices?.getUserMedia) {
    throw new Error("The browser gives no microphone here. Open the app at http://localhost.");
  }
  stopSound(); // Or the microphone hears it
  const view = current;
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch (error) {
    throw new Error(`No microphone: ${error.message}. Allow it for this page and in Windows.`);
  }
  const release = () => stream.getTracks().forEach((track) => track.stop());
  if (view !== current) {
    release();
    return null;
  }
  const recorder = new MediaRecorder(stream);
  const chunks = [];
  let cancelled = false;
  recorder.ondataavailable = (event) => chunks.push(event.data);
  const result = new Promise((resolve) => {
    recorder.onstop = () => {
      release();
      recording = null;
      resolve(cancelled ? null : new Blob(chunks, { type: recorder.mimeType }));
    };
  });
  recorder.start();
  recording = {
    result,
    stop: () => recorder.state === "recording" && recorder.stop(),
    cancel() {
      cancelled = true;
      this.stop();
    },
  };
  return recording;
}

function cancelRecording() {
  recording?.cancel();
}

// Profiles

async function chooseProfile() {
  profile = null;
  const view = show("Who is learning?");
  await attempt(async () => {
    const { profiles, last } = await api("profiles");
    view.add(
      !profiles.length && h("p", { textContent: "Create a profile to start." }),
      menu([
        ...profiles.map((p) => [p.name, () => openProfile(p),
          { className: p.id === last ? "primary" : "" }]),
        ["New profile", newProfile, { className: "gap" }],
      ]),
    );
  });
}

async function openProfile(chosen) {
  profile = chosen;
  if (!profile.learning) return addLanguage();
  await post(`profiles/${profile.id}/select`);
  home();
}

function newProfile() {
  const view = show("New profile", { back: chooseProfile });
  const language = h("select", {},
    Object.entries(meta.languages).map(([code, name]) => h("option", { value: code, textContent: name })));
  view.add(
    h("h2", { textContent: "Your native language. It cannot be changed later." }),
    language,
    h("h2", { textContent: "Your name" }),
    textForm("Name", async (name) => {
      const created = await post("profiles", { name, fluent: language.value });
      await openProfile(created);
    }, { label: "Create", focus: false, maxLength: 80 }),
  );
}

/** Tiles to switch between the languages being learned, and one to add another. */
function languageTiles() {
  const tile = (name, detail, action, props = {}) => {
    const node = button("", () => attempt(action), props);
    node.append(h("strong", { textContent: name }), h("small", { textContent: detail }));
    return node;
  };
  const tiles = Object.entries(profile.levels).map(([code, level]) => {
    const active = code === profile.learning;
    const node = tile(meta.languages[code], meta.levels[level], async () => {
      if (!active) await openProfile(await post(`profiles/${profile.id}/languages/${code}/switch`));
    }, { className: active ? "tile active" : "tile" });
    node.setAttribute("aria-pressed", active);
    return node;
  });
  if (Object.keys(profile.levels).length < Object.keys(meta.languages).length - 1) {
    tiles.push(tile("+", "Add a language", addLanguage, { className: "tile add" }));
  }
  return h("div", { className: "tiles" }, tiles);
}

function home() {
  const view = show("What would you like to do?", { back: chooseProfile });
  $("main").prepend(languageTiles());
  view.add(menu([
    ["New conversation", newConversation, { className: "primary" }],
    ["Conversation history", history],
    ["Exercises", exercises, { className: "gap" }],
    ["Dictionary", dictionary, { className: "gap" }],
    ["Profile", profilePage, { className: "gap" }],
  ]));
}

function addLanguage() {
  const back = profile.learning ? home : chooseProfile;
  const view = show("Which language do you want to learn?", { back });
  const others = Object.keys(meta.languages)
    .filter((code) => code !== profile.fluent && !(profile.learning && code in profile.levels));
  view.add(menu(others.map((code) => [meta.languages[code], () => chooseLevel(code, async (level) => {
    await api(`profiles/${profile.id}/languages/${code}`, { method: "PUT", body: { level } });
    await openProfile(await post(`profiles/${profile.id}/languages/${code}/switch`));
  }, addLanguage)])));
}

function chooseLevel(code, choose, back, preferred) {
  const view = show(`What is your level in ${meta.languages[code]}?`, { back });
  view.add(menu(Object.entries(meta.levels).map(([level, label]) =>
    [label, () => choose(level), { className: level === preferred ? "primary" : "" }])));
}

async function profilePage() {
  const view = show("Profile", { back: home });
  await attempt(async () => {
    const { statistics, conversations } = await api(`profiles/${profile.id}/statistics`);
    const section = (title, props, ...content) =>
      h("section", { className: "card", ...props }, h("h2", { textContent: title }), ...content);
    view.add(
      section("Name", {},
        textForm("Name", async (name) => {
          profile = await api(`profiles/${profile.id}`, { method: "PATCH", body: { name } });
          profilePage();
        }, { value: profile.name, label: "Rename", focus: false, maxLength: 80 })),
      section("Proficiency", {},
        menu(Object.entries(profile.levels).map(([code, level]) => [
          `${meta.languages[code]}: ${meta.levels[level]}`,
          () => chooseLevel(code, async (chosen) => {
            profile = await api(`profiles/${profile.id}/languages/${code}`,
              { method: "PUT", body: { level: chosen } });
            profilePage();
          }, profilePage, level),
        ]))),
      section("Statistics", {},
        h("p", { className: "muted", textContent: `In ${meta.languages[profile.learning]}` }),
        h("table", {}, statistics.map(([name, value]) =>
          h("tr", {}, h("td", { className: "muted", textContent: name }), h("td", { textContent: value }))))),
      section("Vocabulary", {}, menu([["Words by category", wordsByCategory]])),
      section("Danger zone", { className: "card danger" },
        menu([["Delete this profile", async () => {
          const count = conversations
            ? ` and its history (${conversations} conversation${conversations === 1 ? "" : "s"})` : "";
          if (!confirm(`Delete the profile "${profile.name}" with all its languages${count}? It cannot be undone.`)) return;
          await api(`profiles/${profile.id}`, { method: "DELETE" });
          chooseProfile();
        }, { className: "danger" }]])),
    );
  });
}

// Conversations

function newConversation() {
  const view = show("What do you want to talk about?", { back: home });
  const start = async (kind, text = "") => {
    const created = await post(`profiles/${profile.id}/conversations`, { kind, text });
    if (view.alive()) talk(created.id);
  };
  view.add(
    menu([["General conversation, led by the tutor", () => start("general"), { className: "primary" }]]),
    h("h2", { textContent: "My own topic or situation" }),
    textForm("For example: you are a waiter and I want to complain about the soup",
      (text) => text && start("topic", text), { label: "Start", focus: false }),
    h("h2", { textContent: "An article from the web" }),
    textForm("Paste the address of the article", (text) => text && start("article", text),
      { label: "Start", busy: "Reading the article…", focus: false }),
  );
}

async function history() {
  const view = show("Conversation history", { back: home });
  const list = h("div");
  view.add(list);
  await attempt(async () => {
    const path = `profiles/${profile.id}/conversations`;
    let data = await api(path);
    let shown = "";
    while (view.alive()) {
      const ids = data.conversations.map((c) => c.id).join();
      if (ids && ids === shown) {
        // Only the labels change, so that the focus stays where it is.
        [...list.querySelectorAll("button")].forEach((node, i) => {
          const { label } = data.conversations[i];
          if (node.textContent !== label) node.textContent = label;
        });
      } else {
        list.replaceChildren(data.conversations.length
          ? menu(data.conversations.map((c) => [c.label, () => talk(c.id, { browse: true })]))
          : h("p", { textContent: `No conversations in ${meta.languages[profile.learning]} yet.` }));
        shown = ids;
      }
      if (!data.pending) return;
      await new Promise((resolve) => setTimeout(resolve, 2000));
      if (view.alive()) data = await api(`${path}?name=false`);
    }
  });
}

function bubble(message, translate) {
  const tutor = message.role === "tutor";
  const note = message.note.length > 0 && h("p", { className: "note" }, message.note.map(([text, quote]) =>
    h("span", { textContent: text, className: quote ? "quote" : "" })));
  const text = translate && message.translated
    ? message.translated.flatMap(([sentence, translation]) => [
      h("p", { className: "said", textContent: sentence }),
      h("p", { className: "translation", textContent: translation }),
    ])
    : h("p", { className: "said", textContent: message.text });
  return h("div", { className: `card bubble ${message.role}` },
    h("small", { className: "muted", textContent: tutor ? "Tutor" : "You" }), note, text);
}

function entryCard(entry) {
  return h("div", { className: "card dictionary" },
    h("p", {}, h("span", { className: "term", textContent: entry.term }), ` = ${entry.translation}`),
    entry.grammar && h("p", { className: "muted", textContent: entry.grammar }),
    entry.example && h("p", { textContent: entry.example }),
    entry.example && h("p", { className: "muted", textContent: entry.example_translation }));
}

const setting = {
  get: (name) => localStorage.getItem(name) === "on",
  toggle: (name) => localStorage.setItem(name, setting.get(name) ? "off" : "on"),
};

/** One conversation. With browse, it is only read until the user continues it. */
async function talk(id, { browse = false } = {}) {
  let data = null;
  let state = browse ? "browse" : "busy"; // browse, busy, speaking, recording, idle, failed
  let status = browse ? "" : "Getting the tutor ready…";
  let polling = false;
  const extras = []; // Dictionary entries and problems, after the message they follow

  const view = show("Conversation", {
    back: () => finish(),
    scrolls: true,
    onLeave: () => data && data.messages.length && post(`conversations/${id}/leave`).catch(() => {}),
  });
  const when = (states, label) => () => (states.includes(state) ? label : "");
  // Not while only reading: then Space presses the focused button.
  const bindSpace = () => bind(" ",
    () => ({ idle: "Speak", recording: "Stop", speaking: "Skip", failed: "Try again" })[state] || "",
    () => space());
  if (!browse) bindSpace();
  bind("r", when(["idle"], "Replay"), () => replay());
  bind("d", when(["idle"], "Dictionary"), () => lookUp());
  bind("t", "Translate", () => toggle("translate"));
  bind("w", "Words", () => toggle("panel"));
  bind("Escape", () => (state === "browse" ? "Back" : "Finish"), () => finish());
  bind("q", "", () => finish());

  const log = h("div");
  view.add(log);

  function problem(text, className = "error") {
    extras.push({ after: data?.messages.length ?? 0, node: h("p", { className, textContent: text }) });
    draw();
    view.scroll();
  }

  function draw() {
    if (!view.alive() || !data) return;
    $("title").textContent = heading(data.learning, data.level);
    view.title(data.subject);
    const translate = setting.get("translate");
    const nodes = [];
    const after = (count) => extras.filter((e) => e.after === count).map((e) => e.node);
    nodes.push(...after(0));
    data.messages.forEach((message, i) => nodes.push(bubble(message, translate), ...after(i + 1)));
    log.replaceChildren(...nodes);
    drawPanel();
    drawControls();
  }

  function drawPanel() {
    const panel = $("panel");
    panel.hidden = !setting.get("panel");
    if (panel.hidden) return;
    const line = (word, className) => h("p", {},
      h("span", { className, textContent: word.term }),
      h("span", { className: "translation", textContent: `  ${word.translation}` }));
    const seen = new Set();
    const recent = data.messages.filter((m) => m.role === "tutor").slice(-3).reverse()
      .flatMap((m) => m.words || [])
      .filter((w) => !seen.has(w.term.toLowerCase()) && seen.add(w.term.toLowerCase()));
    const none = () => h("p", { className: "muted", textContent: "None yet" });
    panel.replaceChildren(
      h("h2", { textContent: "To revise" }),
      ...(data.words.length ? data.words.slice().reverse().map((w) => line(w, "note")) : [none()]),
      h("h2", { textContent: "In recent sentences" }),
      ...(recent.length ? recent.map((w) => line(w, "good"))
        : [data.pending ? h("p", { className: "muted", textContent: "Translating…" }) : none()]),
    );
  }

  function drawControls() {
    const toggles = [
      button("Translate (t)", () => toggle("translate"), { className: setting.get("translate") ? "on" : "" }),
      button("Words (w)", () => toggle("panel"), { className: setting.get("panel") ? "on" : "" }),
    ];
    let buttons;
    if (state === "browse") {
      buttons = [button("Continue", () => start(), { className: "primary" }),
        button("Words to revise", () => wordsPage()), ...toggles, button("Back", history)];
    } else {
      const main = {
        recording: button("■ Stop (Space)", () => space(), { className: "primary" }),
        speaking: button("Skip (Space)", () => space(), { className: "primary" }),
        failed: button("Try again (Space)", () => space(), { className: "primary" }),
        idle: button("● Speak (Space)", () => space(), { className: "primary" }),
        busy: button("● Speak (Space)", null, { className: "primary", disabled: true }),
      }[state];
      buttons = [main,
        button("Replay (r)", () => replay(), { disabled: state !== "idle" }),
        button("Dictionary (d)", () => lookUp(), { disabled: state !== "idle" }),
        ...toggles, button("Finish (q)", () => finish())];
    }
    $("controls").replaceChildren(h("div", { id: "status", textContent: status }), ...buttons);
  }

  function set(next, text = "") {
    state = next;
    status = text;
    draw();
  }

  const unseen = []; // Problems of background work, which the server tells only once

  async function load() {
    const fresh = await api(`conversations/${id}`);
    if (fresh.problem) unseen.push(fresh.problem);
    return fresh;
  }

  async function refresh() {
    const fresh = await load();
    if (!view.alive()) return;
    const grew = fresh.messages.length !== data?.messages.length;
    const atEnd = $("main").scrollHeight - $("main").scrollTop - $("main").clientHeight < 80;
    data = fresh;
    unseen.splice(0).forEach((text) => problem(text));
    draw();
    if (grew || atEnd) view.scroll();
  }

  /** Wait for translations and words that are made in the background. */
  async function poll() {
    if (polling) return;
    polling = true;
    try {
      while (view.alive() && data?.pending) {
        await new Promise((resolve) => setTimeout(resolve, 1500));
        if (view.alive()) await refresh();
      }
    } catch (error) {
      if (view.alive()) problem(error.message);
    } finally {
      polling = false;
    }
  }

  async function glosses() {
    const all = setting.get("translate");
    if (!all && !setting.get("panel")) return;
    await post(`conversations/${id}/glosses`, { all_turns: all });
    await refresh();
    poll();
  }

  function toggle(name) {
    setting.toggle(name);
    draw();
    if (data) attempt(glosses);
  }

  async function speakLast() {
    const last = [...data.messages].reverse().find((m) => m.role === "tutor");
    if (!last) return set("idle");
    set("speaking", "Speaking…");
    try {
      await say(last.text, data.learning);
    } catch (error) {
      if (view.alive()) problem(error.message);
    }
    if (view.alive() && state === "speaking") set("idle");
  }

  async function tutorTurn() {
    set("busy", "Thinking…");
    try {
      await post(`conversations/${id}/reply`);
      await refresh();
      poll();
    } catch (error) {
      if (!view.alive()) return;
      problem(error.message);
      // It may have been refused because the conversation has moved on.
      await refresh().catch(() => {});
      return set("failed");
    }
    if (view.alive()) await speakLast();
  }

  const tutorIsNext = () => data.messages.at(-1)?.role !== "tutor";

  async function start() {
    bindSpace();
    set("busy", "Getting the tutor ready…");
    try {
      await post("ready");
      await refresh();
    } catch (error) {
      if (!view.alive()) return;
      problem(error.message);
      return set("failed");
    }
    if (!view.alive()) return;
    if (tutorIsNext()) await tutorTurn();
    else set("idle");
  }

  async function listen() {
    set("busy", "Starting the microphone…");
    try {
      const active = await record();
      if (!active) return;
      set("recording", "● Recording…");
      const audio = await active.result;
      if (!audio || !view.alive()) return;
      set("busy", "Transcribing…");
      const { message } = await api(`conversations/${id}/speech`, { method: "POST", raw: audio });
      if (!view.alive()) return;
      if (!message) {
        problem("No speech heard. Please try again, and check your microphone.", "muted");
        return set("idle");
      }
      await refresh();
    } catch (error) {
      if (!view.alive()) return;
      problem(error.message);
      await refresh().catch(() => {});
      return set(tutorIsNext() ? "failed" : "idle");
    }
    await tutorTurn();
  }

  function space() {
    if (state === "browse") return;
    if (state === "recording") recording?.stop();
    else if (state === "speaking") {
      stopSound();
      set("idle");
    } else if (state === "idle") listen();
    else if (state === "failed") start();
  }

  function replay() {
    if (state === "idle") speakLast();
  }

  let form = null;

  function lookUp() {
    if (state !== "idle" || form?.isConnected) return;
    const names = `${meta.languages[data.learning]} or ${meta.languages[data.fluent]}`;
    form = textForm(`Word or phrase in ${names}`, async (text) => {
      if (!text) return form.remove();
      const { entry } = await post(`conversations/${id}/dictionary`, { text });
      if (!view.alive()) return;
      form.remove();
      if (!entry) return problem(`"${text}" was not found.`, "muted");
      extras.push({ after: data.messages.length, node: entryCard(entry) });
      await refresh();
      view.scroll();
      poll();
      await say(entry.term, data.learning);
    }, { label: "Look up", busy: "Looking up…" });
    form.dismiss = () => form.remove();
    $("main").append(form);
    view.scroll();
  }

  /** Let the background work end, then show the words to revise. */
  async function finish() {
    if (state === "browse") return history();
    if (!data) return home();
    stopSound();
    cancelRecording();
    const closing = show("Collecting your words and naming the conversation…");
    closing.add(menu([["Skip", () => wordsPage(), { className: "primary" }]]));
    bind("Escape", "Skip", () => wordsPage());
    await attempt(async () => {
      if (data.messages.length) await post(`conversations/${id}/leave`);
      const deadline = Date.now() + 120000;
      let fresh = await load();
      while (fresh.pending && closing.alive() && Date.now() < deadline) {
        await new Promise((resolve) => setTimeout(resolve, 1000));
        fresh = await load();
      }
      data = fresh;
      if (closing.alive()) await wordsPage();
    });
  }

  /** Words the user removes there are forgotten. */
  async function wordsPage() {
    const back = browse && state === "browse" ? () => talk(id, { browse: true }) : home;
    let close = back;
    const page = show("Words to revise", { back: () => close() });
    await attempt(async () => {
      const fresh = await load();
      if (!page.alive()) return;
      const removed = new Set();
      close = () => attempt(async () => {
        if (removed.size) await post(`conversations/${id}/words/remove`, { terms: [...removed] });
        back();
      });
      page.add(
        unseen.splice(0).map((text) => h("p", { className: "error", textContent: text })),
        !fresh.words.length && h("p", { textContent: "No words to revise in this conversation." }),
        fresh.words.length > 0 && h("table", {},
          h("tr", {}, ["Word", "Translation", "Why", ""].map((t) => h("th", { textContent: t }))),
          fresh.words.map((word) => {
            const row = h("tr", {},
              h("td", { className: "good", textContent: word.term }),
              h("td", { textContent: word.translation }),
              h("td", { className: "muted", textContent: word.reason }));
            const mark = button("Remove", () => {
              const on = !removed.delete(word.term);
              if (on) removed.add(word.term);
              row.classList.toggle("removed", on);
              mark.textContent = on ? "Keep" : "Remove";
            });
            row.append(h("td", {}, mark));
            return row;
          })),
        menu([["Close", close, { className: "primary gap" }]]),
      );
    });
  }

  await attempt(async () => {
    await refresh();
    if (!view.alive()) return;
    draw();
    await glosses();
    poll();
    if (!browse) await start();
  });
}

// Dictionary

function dictionary() {
  const view = show(`Dictionary · ${meta.languages[profile.learning]} and ${meta.languages[profile.fluent]}`,
    { back: home });
  const results = h("div");
  view.add(textForm("Word or phrase in either language", async (text, input) => {
    if (!text) return;
    const { entry } = await post(`profiles/${profile.id}/dictionary`, { text });
    if (!view.alive()) return;
    input.value = "";
    if (!entry) return results.prepend(h("p", { className: "muted", textContent: `"${text}" was not found.` }));
    results.prepend(entryCard(entry));
    await say(entry.term, profile.learning);
  }, { label: "Look up", busy: "Looking up…" }), results);
}

// Words and exercises

async function loadGroups(view) {
  const waiting = h("p", { className: "muted", textContent: "Sorting your words into categories…" });
  view.add(waiting);
  const data = await post(`profiles/${profile.id}/words`);
  waiting.remove();
  if (data.notice) view.add(h("p", { className: "error", textContent: data.notice }));
  if (!data.groups.length) {
    view.add(h("p", { textContent: "No words yet. They come from your conversations." }));
  }
  return data.groups;
}

const groupLabel = (g) =>
  `${g.name} · ${g.words.length} word${g.words.length === 1 ? "" : "s"} · ${g.results}`;

async function wordsByCategory() {
  const view = show("Words by category", { back: profilePage });
  await attempt(async () => {
    const groups = await loadGroups(view);
    view.add(menu(groups.map((g) => [groupLabel(g), () => browseWords(g)])));
  });
}

function browseWords(group) {
  const view = show(group.name, { back: wordsByCategory });
  view.add(h("table", {}, group.words.map((word) => {
    const path = `profiles/${profile.id}/words/${word.id}`;
    const select = h("select", {
      onchange: () => attempt(() => api(path, { method: "PUT", body: { category: select.value } })),
    },
    !word.category && h("option", { value: "", textContent: "Not sorted yet", disabled: true }),
    meta.categories.map((name) => h("option", { value: name, textContent: name })));
    select.value = word.category;
    const row = h("tr", {},
      h("td", {}, h("span", { className: "good", textContent: word.term }), ` = ${word.translation}`,
        h("br"), h("small", { className: "muted", textContent: word.results })),
      h("td", {}, select),
      h("td", {}, button("Remove", () => attempt(async () => {
        if (!confirm(`Remove "${word.term}" and its results?`)) return;
        await api(path, { method: "DELETE" });
        row.remove();
      }), { className: "danger" })));
    return row;
  })));
}

const KINDS = {
  translate: "Translate, by typing or speaking",
  gap: "Fill the gap in a sentence, by typing or speaking",
};

function exercises() {
  const view = show("Exercises", { back: home });
  const learning = meta.languages[profile.learning];
  const fluent = meta.languages[profile.fluent];
  view.add(menu(Object.entries(KINDS).map(([kind, title]) => [title, () => {
    if (kind === "gap") return chooseGroup(kind, true);
    const direction = show(title, { back: exercises });
    direction.add(menu([
      [`${fluent} → ${learning}`, () => chooseGroup(kind, true)],
      [`${learning} → ${fluent}`, () => chooseGroup(kind, false)],
    ]));
  }])));
}

async function chooseGroup(kind, intoLearning) {
  const view = show("Which words?", { back: exercises });
  await attempt(async () => {
    const groups = await loadGroups(view);
    view.add(menu(groups.map((g) => [groupLabel(g), async () => {
      const { words } = await post(`profiles/${profile.id}/rounds`, { group: g.name });
      if (view.alive()) practise(`${KINDS[kind]} · ${g.name}`, kind, intoLearning, words);
    }])));
  });
}

async function practise(title, kind, intoLearning, words) {
  let done = 0;
  let correct = 0;
  let counting = Promise.resolve(); // The request that changes the counts
  const view = show(title, { back: () => summary(), backLabel: "✕ Stop" });

  const status = h("div", { id: "status" });
  function controls(...buttons) {
    if (view.alive()) $("controls").replaceChildren(status, ...buttons);
  }
  function busy(text) {
    status.textContent = text;
    controls();
  }

  /** Buttons, and their shortcuts, until one is chosen. */
  function choose(options) {
    return new Promise((resolve) => {
      status.textContent = "";
      const pick = (value) => {
        for (const option of options) delete keys[option.key];
        resolve(value);
      };
      for (const option of options) if (option.key) bind(option.key, option.name, () => pick(option.value));
      controls(...options.map((o, i) =>
        button(o.label, () => pick(o.value), { className: i ? "" : "primary" })));
    });
  }

  async function summary() {
    const end = show(title);
    bind("Escape", "Close", exercises);
    await counting.catch(() => {}); // Also an answer that is still being checked
    if (!end.alive()) return;
    end.add(
      h("h2", { textContent: done ? `Result: ${correct} of ${done} correct` : "No answers given" }),
      menu([["Close", exercises, { className: "primary" }]]),
    );
  }

  async function speakAnswer(language) {
    busy("Starting the microphone…");
    const active = await record();
    if (!active) return "";
    status.textContent = "● Recording…";
    bind(" ", "Stop", active.stop);
    controls(button("■ Stop (Space)", active.stop, { className: "primary" }));
    const audio = await active.result;
    delete keys[" "];
    if (!audio) return "";
    busy("Transcribing…");
    const { text } = await api(`transcribe?language=${language}`, { method: "POST", raw: audio });
    return text;
  }

  /** The answer, typed or spoken: empty if the user does not know. */
  function getAnswer(task) {
    return new Promise((resolve) => {
      let finished = false;
      const finish = (text) => {
        if (finished) return;
        finished = true;
        delete keys[" "];
        form.remove();
        resolve(text);
      };
      const unknown = button("Don't know", () => finish(""));
      const form = textForm(`${task.language_name}, or press Space to speak`,
        (text) => text && finish(text), { label: "Answer" });
      const input = form.querySelector("input");
      input.onSpace = speak; // While it is empty
      view.add(form);

      async function speak() {
        delete keys[" "]; // One recording at a time
        if (finished) return;
        input.disabled = true;
        let problem = "";
        try {
          const heard = await speakAnswer(task.language);
          if (!view.alive() || finished) return;
          if (heard) return finish(heard);
          problem = "No speech heard. Please try again.";
        } catch (error) {
          problem = error.message;
        }
        if (!view.alive() || finished) return;
        input.disabled = false;
        input.focus();
        waiting(problem);
      }
      function waiting(text = "") {
        status.textContent = text;
        bind(" ", "Speak", speak);
        controls(button("● Speak (Space)", speak, { className: "primary" }), unknown);
      }
      waiting();
      view.scroll();
    });
  }

  /** One word. False if the round cannot go on. */
  async function exercise(word, position) {
    busy(kind === "gap" ? "Writing a sentence…" : "");
    const task = await post(`profiles/${profile.id}/tasks`,
      { word, kind, into_learning: intoLearning });
    if (!view.alive()) return false;
    view.add(h("div", { className: "card dictionary" },
      h("small", { className: "muted", textContent: position }),
      h("p", { className: "term", textContent: task.question }),
      h("p", { className: "translation", textContent: task.hint })));
    view.scroll();
    let result = null;
    while (!result) {
      const given = await getAnswer(task);
      if (!view.alive()) return false;
      busy("Checking…");
      try {
        const answered = post(`tasks/${task.task}/answer`, { text: given }).then((reply) => {
          done += 1;
          correct += reply.correct;
          return reply;
        });
        counting = answered;
        result = await answered;
      } catch (error) {
        if (!view.alive()) return false;
        view.add(h("p", { className: "error", textContent: error.message }));
        if (error.status === 404 || error.status === 409) return true;
      }
    }
    if (!view.alive()) return false;
    const verdict = result.correct ? "Correct" : result.given ? "Not correct" : "Answer";
    view.add(h("div", { className: "card dictionary" },
      h("small", { className: "muted", textContent: verdict }),
      result.given && h("p", { textContent: `You: ${result.given}` }),
      h("p", { className: result.correct ? "good" : "error", textContent: result.solution }),
      result.why && h("p", { className: "note", textContent: result.why })));
    view.scroll();
    say(result.spoken, result.spoken_language).catch((error) =>
      view.add(h("p", { className: "error", textContent: error.message })));

    const options = [{ label: "Next (Enter)", name: "Next", key: "Enter", value: "next" }];
    if (result.given && !result.correct) {
      options.push({ label: "Count as correct (c)", name: "Count as correct", key: "c", value: "overrule" });
    }
    if ((await choose(options)) === "overrule") {
      counting = post(`tasks/${task.task}/overrule`).then(() => (correct += 1));
      await counting;
      view.add(h("p", { className: "muted", textContent: "Counted as correct." }));
    }
    return true;
  }

  await attempt(async () => {
    busy("Getting the tutor ready…");
    await post("ready");
    for (const [index, word] of words.entries()) {
      if (!view.alive()) return;
      try {
        if (!(await exercise(word, `${index + 1} of ${words.length}`))) return;
      } catch (error) {
        if (!view.alive()) return;
        view.add(h("p", { className: "error", textContent: error.message }));
        if ((await choose([{ label: "Go on", name: "Go on", key: "Enter", value: true }])) !== true) return;
      }
    }
    if (view.alive()) summary();
  });
}

(async () => {
  try {
    meta = await api("meta");
    await chooseProfile();
  } catch (error) {
    $("main").textContent = error.message;
  }
})();
