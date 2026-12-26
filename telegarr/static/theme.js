// Runs before the page is drawn, so it never starts in the wrong theme.
// Each device keeps its own choice: midgar, lifestream, or nothing to follow the device.
{
  const light = matchMedia("(prefers-color-scheme: light)");
  const choice = () => { try { return localStorage.getItem("telegarr-theme"); } catch { return null; } };
  window.applyTheme = (chosen = choice()) => {
    const theme = ["midgar", "lifestream"].includes(chosen) ? chosen : light.matches ? "lifestream" : "midgar";
    document.documentElement.dataset.theme = theme;
    document.querySelector("meta[name=theme-color]").content = theme === "lifestream" ? "#e2eee9" : "#091210";
  };
  window.applyTheme();
  light.addEventListener("change", () => window.applyTheme());
  addEventListener("storage", () => window.applyTheme());      // chosen in another tab
}
