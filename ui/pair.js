const ua = navigator.userAgent;
  const name = /iPad/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1) ? "iPad"
    : /iPhone/.test(ua) ? "iPhone" : /Android/.test(ua) ? "Android phone" : /Windows/.test(ua) ? "Windows PC"
    : /Mac/.test(ua) ? "Mac" : "device";
  document.getElementById("f").onsubmit = async (e) => {
    e.preventDefault();
    const btn = document.getElementById("go"), err = document.getElementById("err");
    btn.disabled = true; err.textContent = "";
    try {
      const r = await fetch("/api/pair", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: document.getElementById("code").value, name }) });
      const j = await r.json();
      if (j.ok) location.href = "/"; else err.textContent = j.error || "That didn't work.";
    } catch { err.textContent = "Can't reach EIDOL. Is your computer awake and on the same Wi-Fi?"; }
    btn.disabled = false;
  };
