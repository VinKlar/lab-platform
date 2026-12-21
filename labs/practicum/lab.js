(() => {
const editor = document.querySelector("#sql");
const run = document.querySelector("#run");
const exportButton = document.querySelector("#export");
const statusLine = document.querySelector("#query-status");
const results = document.querySelector("#results");
let lastResult;

async function execute(sql) {
  run.disabled = true;
  exportButton.disabled = true;
  results.replaceChildren();
  statusLine.textContent = "Выполняем запрос…";
  try {
    const response = await fetch("/query", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sql })
    });
    if (!response.ok) throw new Error(await response.text());
    lastResult = await response.json();
    const table = document.createElement("table");
    const head = table.createTHead().insertRow();
    for (const title of lastResult.columns) {
      const cell = document.createElement("th");
      cell.scope = "col";
      cell.textContent = title;
      head.append(cell);
    }
    const body = table.createTBody();
    for (const row of lastResult.rows) {
      const tr = body.insertRow();
      for (const value of row) tr.insertCell().textContent = value ?? "NULL";
    }
    results.append(table);
    statusLine.textContent = "Строк получено: " + lastResult.rows.length;
    exportButton.disabled = false;
  } catch (error) {
    statusLine.textContent = error.message;
  } finally {
    run.disabled = false;
  }
}

run.addEventListener("click", () => execute(editor.value));
editor.addEventListener("keydown", (event) => {
  if (event.ctrlKey && event.key === "Enter" && !run.disabled) {
    event.preventDefault();
    run.click();
  }
});
for (const button of document.querySelectorAll("[data-preview]")) {
  button.addEventListener("click", () => {
    if (!run.disabled) execute("SELECT * FROM " + button.dataset.preview + " LIMIT 12");
  });
}
exportButton.addEventListener("click", () => {
  function csvCell(value) {
    let text = String(value ?? "");
    if (typeof value === "string" && /^\s*[=+@-]/.test(text)) text = "'" + text;
    return '"' + text.replaceAll('"', '""') + '"';
  }
  const csv = [lastResult.columns, ...lastResult.rows].map(row => row.map(csvCell).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "query-result.csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
})();
