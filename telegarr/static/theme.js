// Runs before the page is drawn, so it never starts in the wrong theme.
// Each device keeps its own choice: reactor, wellspring, or nothing to follow the device.
{
  const light = matchMedia("(prefers-color-scheme: light)");
  const choice = () => { try { return localStorage.getItem("telegarr-theme"); } catch { return null; } };
  window.applyTheme = (chosen = choice()) => {
    const theme = ["reactor", "wellspring"].includes(chosen) ? chosen : light.matches ? "wellspring" : "reactor";
    document.documentElement.dataset.theme = theme;
    document.querySelector("meta[name=theme-color]").content = theme === "wellspring" ? "#e2eee9" : "#091210";
  };
  window.applyTheme();
  light.addEventListener("change", () => window.applyTheme());
  addEventListener("storage", () => window.applyTheme());      // chosen in another tab
}
