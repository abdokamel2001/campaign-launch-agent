async function fetchText(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`Request failed: ${res.status}`);
  return await res.text();
}

async function fetchJSON(url, options) {
  const res = await fetch(url, options);
  const data = await res.json();
  if (!res.ok) {
    const msg = data?.detail || data?.error || `Request failed: ${res.status}`;
    throw new Error(msg);
  }
  return data;
}

function setStatus(msg, isError = false) {
  const el = document.getElementById("status");
  el.textContent = msg || "";
  el.style.color = isError ? "#ef4444" : "#9aa7b2";
}

function setLoading(loading) {
  const runBtn = document.getElementById("runBtn");
  runBtn.disabled = loading;
  runBtn.textContent = loading ? "Running..." : "Run";
}

async function loadHealth() {
  try {
    const health = await fetchJSON("/health", { method: "GET" });
    const el = document.getElementById("health");
    el.textContent = `Health: ${health.status} | Model: ${health.openai_model || "N/A"} | Base: ${health.openai_api_base || "N/A"} | API key: ${health.has_api_key ? "yes" : "no"}`;
  } catch {
    // ignore
  }
}

async function main() {
  const briefInput = document.getElementById("briefInput");
  const mdOut = document.getElementById("mdOut");
  const jsonOut = document.getElementById("jsonOut");

  document.getElementById("loadComplete").addEventListener("click", async () => {
    try {
      setStatus("Loading complete example...");
      briefInput.value = await fetchText("/api/examples/brief_complete");
      setStatus("");
    } catch (e) {
      setStatus(String(e.message || e), true);
    }
  });

  document.getElementById("loadIncomplete").addEventListener("click", async () => {
    try {
      setStatus("Loading incomplete example...");
      briefInput.value = await fetchText("/api/examples/brief_incomplete");
      setStatus("");
    } catch (e) {
      setStatus(String(e.message || e), true);
    }
  });

  document.getElementById("runBtn").addEventListener("click", async () => {
    const brief = (briefInput.value || "").trim();
    if (!brief) {
      setStatus("Please paste a campaign brief first.", true);
      return;
    }

    setLoading(true);
    setStatus("Running agent...");
    mdOut.textContent = "";
    jsonOut.textContent = "";

    try {
      const data = await fetchJSON("/api/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ brief }),
      });

      mdOut.textContent = data.markdown || "";
      jsonOut.textContent = JSON.stringify(data.launch_pack || {}, null, 2);
      setStatus("Done.");
    } catch (e) {
      setStatus(String(e.message || e), true);
    } finally {
      setLoading(false);
    }
  });

  await loadHealth();
}

main();
