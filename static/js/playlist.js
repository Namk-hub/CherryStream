(() => {
  const tbody = document.getElementById("playlist-tracks-body");
  if (!tbody) return;

  const reorderUrl = tbody.dataset.reorderUrl;
  const csrfToken =
    document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") || "";
  const statusEl = document.getElementById("reorder-status");

  let draggedRow = null;

  function updateRowNumbers() {
    Array.from(tbody.querySelectorAll("tr.drag-row")).forEach((row, idx) => {
      const posCell = row.querySelector(".js-pos-number");
      if (posCell) posCell.textContent = String(idx + 1);
    });
  }

  async function saveOrder() {
    const songIds = Array.from(tbody.querySelectorAll("tr.drag-row")).map((r) =>
      Number(r.dataset.songId)
    );
    if (statusEl) statusEl.textContent = "Saving order...";
    try {
      const resp = await fetch(reorderUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
          "X-Requested-With": "XMLHttpRequest",
          Accept: "application/json",
        },
        body: JSON.stringify({ song_ids: songIds }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        if (statusEl) statusEl.textContent = data.error || "Could not save track order.";
        return;
      }
      updateRowNumbers();
      if (statusEl) statusEl.textContent = "Track order saved.";
    } catch (_err) {
      if (statusEl) statusEl.textContent = "Network error while saving track order.";
    }
  }

  tbody.addEventListener("dragstart", (e) => {
    const row = e.target.closest("tr.drag-row");
    if (!row) return;
    draggedRow = row;
    row.classList.add("dragging");
    e.dataTransfer.effectAllowed = "move";
  });

  tbody.addEventListener("dragover", (e) => {
    e.preventDefault();
    const targetRow = e.target.closest("tr.drag-row");
    if (!draggedRow || !targetRow || targetRow === draggedRow) return;
    const rect = targetRow.getBoundingClientRect();
    const after = e.clientY > rect.top + rect.height / 2;
    if (after) {
      targetRow.after(draggedRow);
    } else {
      targetRow.before(draggedRow);
    }
  });

  tbody.addEventListener("dragend", () => {
    if (!draggedRow) return;
    draggedRow.classList.remove("dragging");
    draggedRow = null;
    saveOrder();
  });
})();

(() => {
  const searchInput = document.getElementById("playlist-song-search");
  if (!searchInput) return;
  const items = Array.from(document.querySelectorAll(".js-available-song"));
  const emptyEl = document.getElementById("available-songs-empty");

  searchInput.addEventListener("input", () => {
    const query = searchInput.value.trim().toLowerCase();
    let visible = 0;
    items.forEach((item) => {
      const text = item.dataset.searchText || "";
      const match = !query || text.includes(query);
      item.classList.toggle("d-none", !match);
      if (match) visible += 1;
    });
    if (emptyEl) emptyEl.classList.toggle("d-none", visible > 0);
  });
})();
