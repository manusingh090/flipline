"use strict";

// The worker holds Python, so a slow condition can't freeze this page.
const EXAMPLES = [
  {
    name: "Real Celery bug",
    old: "not exchange or not routing_key and exchange_type == 'direct'",
    new: "(not exchange or not routing_key) and exchange_type == 'direct'",
    about: "Celery's real fix from 2017: without the brackets, messages to a fanout exchange took the wrong branch for ten months.",
  },
  {
    name: "Guard after use",
    old: "x is not None and x.flag",
    new: "x.flag and x is not None",
    about: "Same parts, other order. One of them crashes.",
  },
  {
    name: "NaN",
    old: "not (age < 18 or banned)",
    new: "age >= 18 and not banned",
    about: "De Morgan's law looks safe here, but NaN is neither below 18 nor at least 18.",
  },
  {
    name: "Safe rewrite",
    old: 'status == "failed" or status == "expired"',
    new: 'status in ("failed", "expired")',
    about: "Two spellings of one condition.",
  },
  {
    name: "Unknown call",
    old: "is_valid(order) and paid",
    new: "is_valid(order) or paid",
    about: "Flipline never runs is_valid, so it can only say that the answers may differ.",
  },
  {
    name: "Too many cases",
    old: Array.from({ length: 35 }, (_, i) => `v${i}`).join(" and "),
    new: Array.from({ length: 35 }, (_, i) => `v${34 - i}`).join(" and "),
    about: "35 variables have 34 billion combinations. Flipline says it can't decide instead of guessing.",
  },
];

// The versions themselves are in timeline_examples.json, made from tests/fixtures.
const HISTORIES = [
  {
    id: "celery",
    name: "Celery: four real versions",
    about: "One condition in Celery's celery/app/amqp.py, from 2015 to 2017. For a fanout exchange with an empty name, the answer flipped twice.",
  },
  {
    id: "django",
    name: "Django: < became <=",
    about: "The batch_size check of Django's bulk_update(), before and after commit 4996eaa7b5 in June 2022.",
  },
  {
    id: "guard",
    name: "Guard that moved (made up)",
    about: "A made-up history, not from any project: the None check moved behind the attribute it guards, then back.",
  },
];

// Links carry everything after #, so the conditions are never sent to a server.
const MAX_LINK = 2000;

const MEANING = {
  SAME: "Every case in Flipline's model gives the same answer.",
  DIFFERENT: "This input gives different answers.",
  MAYBE: "They differ if a part that Flipline can't evaluate gives the answers shown.",
  UNKNOWN: "Flipline can't decide.",
  UNSUPPORTED: "The condition uses syntax that Flipline doesn't handle.",
  ERROR: "This isn't a Python condition.",
};

const el = (id) => document.getElementById(id);
let worker;
let ready = false;
let latest = 0;
let latestTask = "compare";
let waiting = null;
let histories = null;
let chosen = null;

function start() {
  ready = false;
  worker = new Worker("worker.js");
  worker.onmessage = ({ data }) => {
    if (data.kind === "progress") {
      status(data.text);
    } else if (data.kind === "ready") {
      ready = true;
      status(`Ready, Python ${data.version}`);
      if (waiting) ask(waiting);
    } else if (data.kind === "failed") {
      status(`Python could not start: ${data.text}. Check your connection and reload the page.`);
    } else if (data.kind === "crashed") {
      const task = latestTask;
      restart("Starting Python again");
      const error = "too deeply nested for a browser, so try the command-line tool";
      if (task === "timeline") showTimeline({ answer: { error } });
      else show({ answer: { verdict: "UNKNOWN", reason: error } });
    } else if (data.id === latest) {
      busy(false);
      if (latestTask === "timeline") showTimeline(data);
      else show(data);
    }
  };
  worker.onerror = (event) => status(`The page's worker failed: ${event.message || "it could not load"}`);
}

function restart(reason) {
  worker.terminate();
  latest += 1;
  busy(false);
  status(reason);
  start();
}

function status(text) {
  el("status").textContent = text;
}

function busy(on) {
  el("stop").hidden = !on;
  el("result").setAttribute("aria-busy", String(on && latestTask === "compare"));
  el("timeline-result").setAttribute("aria-busy", String(on && latestTask === "timeline"));
}

function ask(question) {
  latest += 1;
  latestTask = question.task || "compare";
  if (!ready) {
    waiting = question;
    return;
  }
  waiting = null;
  busy(true);
  worker.postMessage({ id: latest, ...question });
}

function compare() {
  ask({
    old: el("old").value,
    new: el("new").value,
    budget: Number(el("budget").value),
  });
}

function row(list, name, value) {
  const term = document.createElement("dt");
  const text = document.createElement("dd");
  term.textContent = name;
  text.textContent = value;
  list.append(term, text);
}

function show({ answer, confirmed }) {
  const kind = answer.error ? "ERROR" : answer.verdict;
  el("result").hidden = false;
  el("verdict").textContent = kind;
  el("verdict").dataset.kind = kind;
  el("label").textContent = answer.label || "";
  el("meaning").textContent = MEANING[kind];
  el("reason").textContent = answer.error || answer.reason || "";

  const values = el("values");
  values.replaceChildren();
  if (answer.witness) {
    for (const [name, value] of Object.entries(answer.witness)) row(values, name, value);
    row(values, "before gives", answer.old);
    row(values, "after gives", answer.new);
  }
  const details = [...(answer.notes || []), ...(answer.assumptions || [])];
  if (kind === "SAME") details.unshift(`checked ${answer.cases_checked} cases`);
  if (confirmed) details.push(confirmed);
  el("details").replaceChildren(
    ...details.map((text) => {
      const item = document.createElement("li");
      item.textContent = text;
      return item;
    }),
  );
  el("replay-block").hidden = !answer.replay;
  el("replay").textContent = answer.replay || "";
  el("test-block").hidden = !answer.test;
  el("test").textContent = answer.test || "";
  el("compare-link-note").textContent = "";
}

function showTimeline({ answer }) {
  el("timeline-result").hidden = false;
  el("timeline-error").textContent = answer.error || "";
  el("timeline-link-note").textContent = "";
  const rows = answer.rows || [];
  const flips = answer.flips || 0;
  el("timeline-summary").textContent = answer.error
    ? ""
    : flips
      ? `The answer flipped ${flips === 1 ? "once" : `${flips} times`} for this input.`
      : "The answer never changed for this input.";
  el("timeline-rows").replaceChildren(
    ...rows.map((row) => {
      const item = document.createElement("li");
      const when = document.createElement("span");
      when.className = "when";
      when.textContent = `${row.date}  ${row.commit}  `;
      const result = document.createElement("span");
      result.className = "answer";
      result.textContent = row.answer;
      item.append(when, result);
      if (row.flipped) {
        const flipped = document.createElement("span");
        flipped.className = "flipped";
        flipped.textContent = "  answer flipped";
        item.append(flipped);
      }
      const code = document.createElement("code");
      code.textContent = row.condition;
      item.append(code);
      return item;
    }),
  );
  const last = rows.length ? "The oldest version shown is where the condition was introduced." : "";
  el("timeline-stopped").textContent = answer.stopped ? `Stopped: ${answer.stopped}` : last;
}

function runTimeline() {
  if (!chosen) return;
  ask({ task: "timeline", example: chosen.id, case: el("case").value });
}

function loadHistory(example, givenCase) {
  chosen = example;
  el("history-about").textContent = example.about;
  el("case").value = givenCase ?? (histories ? histories[example.id].case : "");
  for (const button of el("histories").children) {
    button.setAttribute("aria-pressed", String(button.dataset.id === example.id));
  }
  runTimeline();
}

function select(tab) {
  for (const [name, panel] of [["compare", "compare"], ["timeline", "timeline"]]) {
    const on = name === tab;
    el(`tab-${name}`).setAttribute("aria-selected", String(on));
    el(`tab-${name}`).tabIndex = on ? 0 : -1;
    el(panel).hidden = !on;
  }
}

function shareLink(fields, note) {
  const link = `${location.origin}${location.pathname}#${new URLSearchParams(fields)}`;
  if (link.length > MAX_LINK) {
    el(note).textContent = `This is too long to share as a link (over ${MAX_LINK.toLocaleString("en")} characters).`;
    return;
  }
  navigator.clipboard.writeText(link).then(
    () => (el(note).textContent = "Link copied."),
    () => (el(note).textContent = link),
  );
}

// A link holds only text for the fields; it is never shown as HTML.
function openLink() {
  const fields = new URLSearchParams(location.hash.slice(1));
  if (fields.has("old") && fields.has("new")) {
    select("compare");
    el("old").value = fields.get("old");
    el("new").value = fields.get("new");
    el("about").textContent = "";
    for (const button of el("examples").children) button.setAttribute("aria-pressed", "false");
    compare();
    return true;
  }
  const example = HISTORIES.find((item) => item.id === fields.get("example"));
  if (example) {
    select("timeline");
    loadHistory(example, fields.has("case") ? fields.get("case") : undefined);
    return true;
  }
  return false;
}

function load(example) {
  el("old").value = example.old;
  el("new").value = example.new;
  el("about").textContent = example.about;
  for (const button of el("examples").children) {
    button.setAttribute("aria-pressed", String(button.textContent === example.name));
  }
  compare();
}

for (const example of EXAMPLES) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = example.name;
  button.addEventListener("click", () => load(example));
  el("examples").append(button);
}

el("form").addEventListener("submit", (event) => {
  event.preventDefault();
  compare();
});

for (const box of [el("old"), el("new")]) {
  box.addEventListener("input", () => {
    el("about").textContent = "";
    for (const button of el("examples").children) button.setAttribute("aria-pressed", "false");
  });
  box.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) compare();
  });
}

el("stop").addEventListener("click", () => restart("Stopped. Starting Python again"));

for (const example of HISTORIES) {
  const button = document.createElement("button");
  button.type = "button";
  button.dataset.id = example.id;
  button.textContent = example.name;
  button.addEventListener("click", () => loadHistory(example));
  el("histories").append(button);
}

el("timeline-form").addEventListener("submit", (event) => {
  event.preventDefault();
  runTimeline();
});

el("case").addEventListener("input", () => {
  clearTimeout(el("case").pending);
  el("case").pending = setTimeout(runTimeline, 400);
});

for (const name of ["compare", "timeline"]) {
  el(`tab-${name}`).addEventListener("click", () => {
    select(name);
    if (name === "timeline" && !chosen) loadHistory(HISTORIES[0]);
  });
}

el("tab-compare").parentElement.addEventListener("keydown", (event) => {
  if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
  const next = el("tab-compare").getAttribute("aria-selected") === "true" ? "timeline" : "compare";
  el(`tab-${next}`).click();
  el(`tab-${next}`).focus();
});

el("compare-link").addEventListener("click", () =>
  shareLink({ old: el("old").value, new: el("new").value }, "compare-link-note"),
);
el("timeline-link").addEventListener("click", () =>
  shareLink({ example: chosen.id, case: el("case").value }, "timeline-link-note"),
);

window.addEventListener("hashchange", openLink);

fetch("timeline_examples.json", { cache: "no-cache" })
  .then((response) => response.json())
  .then((data) => {
    histories = data;
    if (chosen && !el("case").value) loadHistory(chosen);
  })
  .catch(() => status("The timeline examples could not be loaded."));

for (const button of document.querySelectorAll("[data-copy]")) {
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(el(button.dataset.copy).textContent);
      button.textContent = "Copied";
    } catch {
      button.textContent = "Select the text to copy it";
    }
    setTimeout(() => (button.textContent = "Copy"), 2000);
  });
}

start();
if (!openLink()) load(EXAMPLES[0]);
