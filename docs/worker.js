"use strict";

// Runs the real Flipline source in a Python that lives in the browser (Pyodide).
const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.29.3/full/";

const starting = (async () => {
  postMessage({ kind: "progress", text: "Loading Python, a few seconds the first time" });
  importScripts(`${PYODIDE}pyodide.js`);
  const [python, files, page, histories] = await Promise.all([
    loadPyodide({ indexURL: PYODIDE }),
    load("flipline_bundle.json").then((response) => response.json()),
    load("playground.py").then((response) => response.text()),
    load("timeline_examples.json").then((response) => response.text()),
  ]);
  const pages = { "playground.py": page, "timeline_examples.json": histories };
  for (const [name, text] of Object.entries({ ...files, ...pages })) {
    const path = `/flipline/${name}`;
    python.FS.mkdirTree(path.slice(0, path.lastIndexOf("/")));
    python.FS.writeFile(path, text);
  }
  python.runPython("import sys; sys.path.insert(0, '/flipline'); import playground");
  const version = python.runPython("sys.version.split()[0]");
  postMessage({ kind: "ready", version });
  return python;
})();

starting.catch((error) => postMessage({ kind: "failed", text: String(error.message || error) }));

async function load(name) {
  const response = await fetch(name, { cache: "no-cache" });
  if (!response.ok) throw new Error(`${name}: ${response.status}`);
  return response;
}

// The replay is a separate program, so running it checks Flipline's answer with
// Python itself. It holds only comparisons on values that Flipline made up.
function confirm(python, answer) {
  const printed = [];
  python.setStdout({ batched: (line) => printed.push(line) });
  const names = python.runPython("{'__name__': '__main__'}");
  try {
    python.runPython(answer.program, { globals: names });
  } finally {
    names.destroy();
    python.setStdout();
  }
  const right = printed[0] === answer.old && printed[1] === answer.new;
  const found = `this page's Python gives ${printed.join(" and ")}`;
  return right ? `replay checked: ${found}` : `replay FAILED: ${found}`;
}

onmessage = async ({ data }) => {
  const python = await starting;
  try {
    const playground = python.globals.get("playground");
    if (data.task === "timeline") {
      const answer = JSON.parse(playground.timeline(data.example, data.case));
      postMessage({ kind: "answer", id: data.id, answer });
      return;
    }
    const answer = JSON.parse(playground.answer(data.old, data.new, data.budget));
    const confirmed = answer.program ? confirm(python, answer) : null;
    postMessage({ kind: "answer", id: data.id, answer, confirmed });
  } catch (error) {
    // A browser gives Python much less stack than a computer does. Running out of
    // it ends this Python for good, so the page has to start a new one.
    if (!error.type) {
      postMessage({ kind: "crashed", id: data.id });
      return;
    }
    const last = String(error.message || error).trim().split("\n").pop();
    postMessage({ kind: "answer", id: data.id, answer: { error: `bug: ${last}` } });
  }
};
