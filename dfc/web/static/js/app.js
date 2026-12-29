/* dfc dashboard client */
"use strict";

const $ = (s) => document.querySelector(s);
const state = { compressFile: null, decFile: null, verFile: null, verMan: null };
const charts = {};

/* ---------- tabs ---------- */
document.querySelectorAll(".tab").forEach((t) => {
  t.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((x) => x.classList.remove("active"));
    document.querySelectorAll(".panel").forEach((x) => x.classList.remove("active"));
    t.classList.add("active");
    $("#tab-" + t.dataset.tab).classList.add("active");
    if (t.dataset.tab === "analytics") loadStats();
    if (t.dataset.tab === "history") loadHistory();
  });
});

/* ---------- drag & drop + file pickers ---------- */
function bindDropzone(zoneSel, inputSel, nameSel, key) {
  const zone = $(zoneSel), input = $(inputSel), nameEl = $(nameSel);
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("drag"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("drag"));
  zone.addEventListener("drop", (e) => {
    e.preventDefault(); zone.classList.remove("drag");
    if (e.dataTransfer.files.length) { input.files = e.dataTransfer.files; pick(input, nameEl, key); }
  });
  input.addEventListener("change", () => pick(input, nameEl, key));
}
function pick(input, nameEl, key) {
  const f = input.files[0];
  state[key] = f || null;
  nameEl.textContent = f ? `${f.name} (${formatBytes(f.size)})` : "";
  refreshButtons();
}
function formatBytes(n) {
  if (n < 1024) return n + " B";
  const u = ["KB", "MB", "GB"]; let i = -1;
  do { n /= 1024; i++; } while (n >= 1024 && i < u.length - 1);
  return n.toFixed(1) + " " + u[i];
}

bindDropzone("#dropzone", "#file-input", "#file-name", "compressFile");
bindDropzone("#dropzone-dec", "#file-input-dec", "#file-name-dec", "decFile");
bindDropzone("#dropzone-ver", "#file-input-ver", "#file-name-ver", "verFile");
$("#file-input-verman").addEventListener("change", (e) => {
  state.verMan = e.target.files[0] || null;
  $("#file-name-verman").textContent = state.verMan ? state.verMan.name : "";
  refreshButtons();
});

function refreshButtons() {
  $("#compress-btn").disabled = !state.compressFile;
  $("#decompress-btn").disabled = !state.decFile;
  $("#verify-btn").disabled = !state.verFile;
}

/* ---------- submit helper ---------- */
async function postForm(url, fd) {
  let r;
  try {
    r = await fetch(url, { method: "POST", body: fd });
  } catch (e) {
    throw new Error("network error — could not reach the server");
  }
  let j;
  try {
    j = await r.json();
  } catch (e) {
    throw new Error(`server returned an unexpected response (HTTP ${r.status})`);
  }
  return j;
}

/* ---------- job polling ---------- */
function pollJob(jobId, { onProgress, onDone, onError, wrap }) {
  const timer = setInterval(async () => {
    try {
      const r = await fetch(`/api/jobs/${jobId}`);
      const j = await r.json();
      if (!j.ok) throw new Error(j.error);
      const job = j.job;
      if (job.status === "running" || job.status === "queued") {
        onProgress && onProgress(job);
      } else if (job.status === "done") {
        clearInterval(timer);
        onDone(job.result);
      } else {
        clearInterval(timer);
        onError(job.error || "job failed");
      }
    } catch (e) {
      clearInterval(timer);
      onError(e.message);
    }
  }, 400);
}
function showProgress(wrapSel, barSel, pctSel, label) {
  $(wrapSel).classList.remove("hidden");
  $(barSel).style.width = "0%";
  $(pctSel).textContent = label || "0%";
}
function setProgress(barSel, pctSel, job) {
  const bar = $(barSel);
  if (job.progress < 0) {
    // indeterminate: engine reports no byte-level progress for this job kind
    bar.classList.add("indeterminate");
    bar.style.width = "100%";
    $(pctSel).textContent = job.progress_label || "working…";
    return;
  }
  bar.classList.remove("indeterminate");
  bar.style.width = Math.min(100, job.progress) + "%";
  $(pctSel).textContent = job.progress_label || Math.round(job.progress) + "%";
}
function hideProgress(wrapSel) { $(wrapSel).classList.add("hidden"); }

/* ---------- compress ---------- */
$("#compress-btn").addEventListener("click", async () => {
  const fd = new FormData();
  fd.append("file", state.compressFile);
  fd.append("mode", $("#mode-select").value);
  fd.append("codec", $("#codec-select").value);
  const dict = $("#dict-input").files[0];
  if (dict) fd.append("dictionary", dict);

  $("#compress-result").className = "result empty";
  $("#compress-result").textContent = "Compressing…";
  showProgress("#compress-progress", "#compress-bar", "#compress-pct");

  let j;
  try {
    j = await postForm("/api/compress", fd);
  } catch (e) {
    $("#compress-result").innerHTML = `<span class="error-box">${esc(e.message)}</span>`;
    hideProgress("#compress-progress");
    return;
  }
  if (!j.ok) { $("#compress-result").innerHTML = `<span class="error-box">${esc(j.error)}</span>`; hideProgress("#compress-progress"); return; }

  pollJob(j.job_id, {
    onProgress: (job) => setProgress("#compress-bar", "#compress-pct", job),
    onError: (e) => { $("#compress-result").innerHTML = `<span class="error-box">${esc(e)}</span>`; hideProgress("#compress-progress"); },
    onDone: (res) => {
      hideProgress("#compress-progress");
      renderCompressResult(res);
      loadHistory();
    },
  });
});

function renderCompressResult(res) {
  const saved = res.original_size - res.compressed_size;
  const savedPct = res.original_size ? (saved / res.original_size * 100) : 0;
  $("#compress-result").className = "result";
  $("#compress-result").innerHTML = `
    <div class="metric-grid">
      <div class="metric"><div class="v">${formatBytes(res.original_size)}</div><div class="k">original</div></div>
      <div class="metric"><div class="v">${formatBytes(res.compressed_size)}</div><div class="k">compressed</div></div>
      <div class="metric"><div class="v saved">${formatBytes(saved)}</div><div class="k">saved (${savedPct.toFixed(1)}%)</div></div>
      <div class="metric"><div class="v">${(res.ratio * 100).toFixed(2)}%</div><div class="k">ratio</div></div>
      <div class="metric"><div class="v">${esc(res.codec)}</div><div class="k">codec · lvl ${res.level}</div></div>
      <div class="metric"><div class="v">${res.elapsed.toFixed(3)}s</div><div class="k">time</div></div>
    </div>
    <a class="btn primary" href="/api/files/${res.output_token}/download">Download ${esc(res.filename)}</a>
    ${res.manifest_token ? `<a class="btn" href="/api/files/${res.manifest_token}/download">Manifest</a>` : ""}
    ${res.warnings && res.warnings.length ? `<div class="warn">${res.warnings.map(esc).join("<br>")}</div>` : ""}
    ${res.reasons && res.reasons.length ? `<details class="reasons"><summary>Selection reasoning</summary><ul>${res.reasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul></details>` : ""}
  `;
}

/* ---------- decompress ---------- */
$("#decompress-btn").addEventListener("click", async () => {
  const fd = new FormData();
  fd.append("file", state.decFile);
  const dict = $("#dict-input-dec").files[0];
  if (dict) fd.append("dictionary", dict);
  const man = $("#man-input-dec").files[0];
  if (man) fd.append("manifest", man);

  $("#dec-result").className = "result empty";
  $("#dec-result").textContent = "Decompressing…";
  showProgress("#dec-progress", "#dec-bar", "#dec-pct", "working");
  let j;
  try {
    j = await postForm("/api/decompress", fd);
  } catch (e) {
    $("#dec-result").innerHTML = `<span class="error-box">${esc(e.message)}</span>`;
    hideProgress("#dec-progress");
    return;
  }
  if (!j.ok) { $("#dec-result").innerHTML = `<span class="error-box">${esc(j.error)}</span>`; hideProgress("#dec-progress"); return; }
  pollJob(j.job_id, {
    onProgress: (job) => setProgress("#dec-bar", "#dec-pct", job),
    onError: (e) => { $("#dec-result").innerHTML = `<span class="error-box">${esc(e)}</span>`; hideProgress("#dec-progress"); },
    onDone: (res) => {
      hideProgress("#dec-progress");
      $("#dec-result").className = "result";
      $("#dec-result").innerHTML = `
        <div class="metric-grid">
          <div class="metric"><div class="v">${esc(res.codec)}</div><div class="k">codec</div></div>
          <div class="metric"><div class="v">${res.elapsed.toFixed(3)}s</div><div class="k">time</div></div>
          <div class="metric"><div class="v">${res.verified === true ? "yes" : res.verified === false ? "NO" : "n/a"}</div><div class="k">checksum verified</div></div>
        </div>
        <a class="btn primary" href="/api/files/${res.output_token}/download">Download ${esc(res.filename)}</a>`;
      loadHistory();
    },
  });
});

/* ---------- verify ---------- */
$("#verify-btn").addEventListener("click", async () => {
  const fd = new FormData();
  fd.append("file", state.verFile);
  if (state.verMan) fd.append("manifest", state.verMan);
  $("#verify-result").className = "result empty";
  $("#verify-result").textContent = "Verifying…";
  showProgress("#ver-progress", "#ver-bar", "#ver-pct", "working");
  let j;
  try {
    j = await postForm("/api/verify", fd);
  } catch (e) {
    $("#verify-result").innerHTML = `<span class="error-box">${esc(e.message)}</span>`;
    hideProgress("#ver-progress");
    return;
  }
  if (!j.ok) { $("#verify-result").innerHTML = `<span class="error-box">${esc(j.error)}</span>`; hideProgress("#ver-progress"); return; }
  pollJob(j.job_id, {
    onProgress: (job) => setProgress("#ver-bar", "#ver-pct", job),
    onError: (e) => { $("#verify-result").innerHTML = `<span class="error-box">${esc(e)}</span>`; hideProgress("#ver-progress"); },
    onDone: (res) => {
      hideProgress("#ver-progress");
      $("#verify-result").className = "result";
      const lis = res.checks.map((c) =>
        `<li class="${c.ok ? "ok" : "fail"}">${c.ok ? "✓" : "✗"} ${esc(c.name)} — ${esc(c.detail)}</li>`).join("");
      $("#verify-result").innerHTML = `
        <div class="metric-grid">
          <div class="metric"><div class="v" style="color:${res.ok ? "var(--green)" : "var(--red)"}">${res.ok ? "PASSED" : "FAILED"}</div><div class="k">${esc(res.codec || "")} integrity</div></div>
        </div>
        <ul class="checks">${lis}</ul>`;
      loadHistory();
    },
  });
});

/* ---------- analytics ---------- */
async function loadStats() {
  let j;
  try {
    const r = await fetch("/api/stats");
    j = await r.json();
  } catch (e) { return; }
  if (!j.ok) return;
  const codecs = j.stats.codecs || [];
  $("#stats-empty").style.display = codecs.length ? "none" : "block";
  const labels = codecs.map((c) => c.codec);
  const ratios = codecs.map((c) => +(c.avg_ratio * 100).toFixed(2));
  const times = codecs.map((c) => c.avg_elapsed);
  drawChart("chart-ratio", "bar", labels, ratios, "Avg ratio (%)");
  drawChart("chart-time", "bar", labels, times, "Avg compress time (s)");
}
function drawChart(id, type, labels, data, label) {
  const ctx = document.getElementById(id);
  if (!ctx || typeof Chart === "undefined") return;
  if (charts[id]) charts[id].destroy();
  charts[id] = new Chart(ctx, {
    type,
    data: { labels, datasets: [{ label, data, backgroundColor: "#58a6ff" }] },
    options: { plugins: { legend: { display: false } },
               scales: { y: { beginAtZero: true } } },
  });
}

$("#bench-btn").addEventListener("click", async () => {
  const fd = new FormData();
  fd.append("size_mb", $("#bench-size").value);
  fd.append("iterations", $("#bench-iter").value);
  $("#bench-result").className = "result empty";
  $("#bench-result").textContent = "Benchmark running…";
  showProgress("#bench-progress", "#bench-bar", "#bench-pct", "queued");
  let j;
  try {
    j = await postForm("/api/benchmark", fd);
  } catch (e) {
    $("#bench-result").innerHTML = `<span class="error-box">${esc(e.message)}</span>`;
    hideProgress("#bench-progress");
    return;
  }
  if (!j.ok) { $("#bench-result").innerHTML = `<span class="error-box">${esc(j.error)}</span>`; hideProgress("#bench-progress"); return; }
  pollJob(j.job_id, {
    onProgress: (job) => setProgress("#bench-bar", "#bench-pct", job),
    onError: (e) => { $("#bench-result").innerHTML = `<span class="error-box">${esc(e)}</span>`; hideProgress("#bench-progress"); },
    onDone: (res) => {
      hideProgress("#bench-progress");
      const rows = res.rows.map((r) =>
        `<tr><td>${esc(r.dataset)}</td><td>${esc(r.codec)}</td><td>${(r.ratio*100).toFixed(1)}%</td><td>${r.compress_time}s</td><td>${r.compress_mbps} MB/s</td></tr>`).join("");
      $("#bench-result").className = "result";
      $("#bench-result").innerHTML = `
        <div class="warn">${esc(res.label)} — ${res.size_mb} MB × ${res.iterations} iter</div>
        <div class="table-wrap" style="margin-top:.6rem"><table class="table"><thead><tr><th>dataset</th><th>codec</th><th>ratio</th><th>ctime</th><th>MB/s</th></tr></thead><tbody>${rows}</tbody></table></div>`;
    },
  });
});

/* ---------- history ---------- */
async function loadHistory() {
  let j;
  try {
    const r = await fetch("/api/history?limit=100");
    j = await r.json();
  } catch (e) { return; }
  if (!j.ok) return;
  const rows = (j.history || []).map((h) => `<tr>
    <td>${new Date(h.ts * 1000).toLocaleString()}</td>
    <td>${esc(h.kind)}</td><td>${esc(h.filename)}</td>
    <td>${esc(h.codec || "-")}</td><td>${esc(h.mode || "-")}</td>
    <td>${h.original_size != null ? formatBytes(h.original_size) : "-"}</td>
    <td>${h.compressed_size != null ? formatBytes(h.compressed_size) : "-"}</td>
    <td>${h.ratio != null ? (h.ratio * 100).toFixed(1) + "%" : "-"}</td>
    <td>${h.elapsed != null ? h.elapsed.toFixed(3) + "s" : "-"}</td>
  </tr>`).join("");
  $("#history-table tbody").innerHTML = rows;
  $("#history-empty").style.display = rows ? "none" : "block";
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
