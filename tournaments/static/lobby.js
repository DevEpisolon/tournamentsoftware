// Show new players in the lobby as they join, and move everyone along when the host starts.
setInterval(async () => {
  if (document.hidden) return;
  try {
    const response = await fetch(location.pathname);
    if (!response.ok) return;
    const page = new DOMParser().parseFromString(await response.text(), "text/html");
    const now = document.getElementById("entrants");
    const next = page.getElementById("entrants");
    if (!next) location.reload();
    else if (next.dataset.players !== now.dataset.players) now.replaceWith(next);
  } catch { /* offline for a moment: try again next time */ }
}, 4000);
