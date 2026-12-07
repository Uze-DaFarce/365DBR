(() => {
  const gf = document.getElementById("dbr-gfonts");
  if (gf) {
    if (gf.sheet) {
      gf.media = "all";
    } else {
      gf.addEventListener("load", () => {
        gf.media = "all";
      });
    }
  }

  if (!("serviceWorker" in navigator)) return;
  const registerSw = () => {
    navigator.serviceWorker
      .register("/365DBR/sw.js", { scope: "/365DBR/", updateViaCache: "none" })
      .then((reg) => reg.update().catch(() => {}))
      .catch((err) => console.warn("[365DBR PWA] SW registration failed:", err));
  };
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", registerSw, { once: true });
  } else {
    registerSw();
  }
})();
