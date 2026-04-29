(function () {
  function toInt(value) {
    const parsed = Number.parseInt(value || "", 10);
    return Number.isFinite(parsed) ? parsed : 0;
  }

  function mount(root) {
    const select = root.querySelector("[data-total-floors-select]");
    const floorInput = root.querySelector("[data-floor-input]");
    const grid = root.querySelector("[data-floor-grid]");
    const summary = root.querySelector("[data-floor-selected-label]");
    const empty = root.querySelector("[data-floor-empty]");
    const shell = root.querySelector(".floor-grid-shell");
    if (!select || !floorInput || !grid || !summary || !empty) {
      return;
    }

    function updateSummary(totalFloors, floor) {
      if (totalFloors > 0 && floor > 0) {
        summary.textContent = `${root.dataset.selectedLabel}: ${floor}/${totalFloors}`;
        summary.classList.add("active");
        return;
      }
      summary.textContent = root.dataset.floorLabel || "";
      summary.classList.remove("active");
    }

    function render() {
      const totalFloors = toInt(select.value);
      let selectedFloor = toInt(floorInput.value);

      if (!totalFloors) {
        grid.innerHTML = "";
        floorInput.value = "";
        empty.hidden = false;
        empty.textContent = root.dataset.emptyText || "";
        if (shell) {
          shell.classList.remove("has-floors");
          shell.style.removeProperty("--floor-count");
          shell.style.removeProperty("--floor-tile-height");
        }
        updateSummary(0, 0);
        return;
      }

      if (selectedFloor > totalFloors) {
        selectedFloor = 0;
        floorInput.value = "";
      }

      grid.innerHTML = "";
      empty.hidden = true;
      if (shell) {
        shell.classList.add("has-floors");
        shell.style.setProperty("--floor-count", String(totalFloors));
        shell.style.setProperty(
          "--floor-tile-height",
          `${Math.max(40, Math.min(72, Math.round(520 / Math.max(totalFloors, 1))))}px`
        );
      }

      for (let floor = totalFloors; floor >= 1; floor -= 1) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = `floor-tile${floor === selectedFloor ? " active" : ""}${floor === 1 ? " ground-floor" : ""}${floor === totalFloors ? " top-floor" : ""}`;
        button.setAttribute("aria-pressed", floor === selectedFloor ? "true" : "false");
        button.setAttribute("aria-label", `${floor}/${totalFloors}`);
        button.innerHTML = `
          <span class="floor-tile-windows" aria-hidden="true">
            <span class="floor-window"></span>
            <span class="floor-window"></span>
          </span>
          <span class="floor-tile-number">
            <span class="floor-tile-number-value">${floor}</span>
          </span>
          <span class="floor-tile-accent" aria-hidden="true"></span>
        `;
        button.addEventListener("click", function () {
          floorInput.value = String(floor);
          render();
        });
        grid.appendChild(button);
      }

      updateSummary(totalFloors, selectedFloor);
    }

    select.addEventListener("change", render);
    render();
  }

  window.HomeRentFloorSelector = { mount: mount };
})();
