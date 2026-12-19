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
let waiting = null;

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
      restart("Starting Python again");
      const error = "too deeply nested for a browser, so try the command-line tool";
      show({ answer: { verdict: "UNKNOWN", reason: error } });
    } else if (data.id === latest) {
      busy(false);
      show(data);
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
  el("result").setAttribute("aria-busy", String(on));
}

function ask(question) {
  latest += 1;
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
load(EXAMPLES[0]);
