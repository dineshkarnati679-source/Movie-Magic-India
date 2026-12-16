document.addEventListener("DOMContentLoaded", () => {
  // Horizontal movie shelf scroll buttons
  document.querySelectorAll("[data-shelf-scroll]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const shelf = document.getElementById(btn.dataset.shelfScroll);
      if (!shelf) return;
      const dir = Number(btn.dataset.dir || 1);
      shelf.scrollBy({ left: dir * 460, behavior: "smooth" });
    });
  });

  // Password visibility toggles (login / register)
  document.querySelectorAll("[data-toggle-password]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = document.getElementById(btn.dataset.togglePassword);
      if (!target) return;
      const isPassword = target.type === "password";
      target.type = isPassword ? "text" : "password";
      btn.innerHTML = isPassword
        ? '<i class="bi bi-eye-slash"></i>'
        : '<i class="bi bi-eye"></i>';
    });
  });

  // Booking page interactive seat map, theatre & booked-seat synchronization
  const form = document.getElementById("bookingForm");
  if (!form) return;

  const movieId = form.dataset.movieId || "";
  const price = Number(form.dataset.price || 0);
  const citySelect = document.getElementById("citySelect");
  const theatreSelect = document.getElementById("theatreSelect");
  const dateInput = document.getElementById("showDate");
  const showTimeInputs = [...form.querySelectorAll('input[name="show_time"]')];
  const seatBoxes = [...form.querySelectorAll('input[name="seats"]')];

  const countEl = document.getElementById("seatCount");
  const totalEl = document.getElementById("totalPrice");
  const seatsListEl = document.getElementById("selectedSeatsList");
  const bookedCountEl = document.getElementById("bookedCount");
  const availCountEl = document.getElementById("availCount");

  function getSelectedShowTime() {
    const checked = showTimeInputs.find((r) => r.checked);
    return checked ? checked.value : "";
  }

  function updateSummary() {
    const selected = seatBoxes.filter((b) => b.checked && !b.disabled);
    const bookedCount = seatBoxes.filter((b) => b.disabled).length;
    const availCount = seatBoxes.length - bookedCount;

    if (countEl) countEl.textContent = selected.length;
    if (totalEl) totalEl.textContent = "₹" + (selected.length * price).toLocaleString("en-IN");
    if (seatsListEl) {
      if (selected.length) {
        seatsListEl.innerHTML = selected
          .map((b) => `<span class="selected-seat-pill">${b.value}</span>`)
          .join("");
      } else {
        seatsListEl.textContent = "None";
      }
    }
    if (bookedCountEl) bookedCountEl.textContent = bookedCount;
    if (availCountEl) availCountEl.textContent = availCount;
  }

  function applyBookedSeats(bookedList) {
    const bookedSet = new Set(bookedList || []);
    seatBoxes.forEach((box) => {
      const isBooked = bookedSet.has(box.value);
      box.disabled = isBooked;
      if (isBooked) {
        box.checked = false;
      }
      const label = box.closest(".seat");
      if (label) {
        label.title = isBooked ? `Seat ${box.value} (Booked)` : `Seat ${box.value} (Available - ₹${price})`;
      }
    });
    updateSummary();
  }

  async function refreshBookedSeats() {
    if (!movieId || !citySelect || !theatreSelect || !dateInput) return;
    const params = new URLSearchParams({
      movie_id: movieId,
      city: citySelect.value,
      theatre: theatreSelect.value,
      show_date: dateInput.value,
      show_time: getSelectedShowTime(),
    });
    try {
      const res = await fetch(`/api/booked-seats?${params.toString()}`);
      if (!res.ok) return;
      const data = await res.json();
      applyBookedSeats(data.booked_seats || []);
    } catch (err) {
      console.warn("Could not refresh booked seats:", err);
    }
  }

  async function refreshTheatres() {
    if (!citySelect || !theatreSelect) return;
    try {
      const res = await fetch(`/api/theatres?city=${encodeURIComponent(citySelect.value)}`);
      if (!res.ok) return;
      const data = await res.json();
      const theatres = data.theatres || [];
      theatreSelect.innerHTML = "";
      theatres.forEach((name) => {
        const opt = document.createElement("option");
        opt.value = name;
        opt.textContent = name;
        theatreSelect.appendChild(opt);
      });
      await refreshBookedSeats();
    } catch (err) {
      console.warn("Could not refresh theatres:", err);
    }
  }

  if (dateInput) {
    const today = new Date();
    const localToday = new Date(today.getTime() - today.getTimezoneOffset() * 60000)
      .toISOString()
      .slice(0, 10);
    dateInput.min = localToday;
    if (!dateInput.value || dateInput.value < localToday) {
      dateInput.value = localToday;
    }
  }

  document.querySelectorAll(".date-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      if (!dateInput) return;
      dateInput.value = chip.dataset.date;
      document.querySelectorAll(".date-chip").forEach((c) => c.classList.remove("active"));
      chip.classList.add("active");
      refreshBookedSeats();
    });
  });

  if (dateInput) {
    dateInput.addEventListener("change", () => {
      document.querySelectorAll(".date-chip").forEach((c) => {
        c.classList.toggle("active", c.dataset.date === dateInput.value);
      });
      refreshBookedSeats();
    });
  }

  if (citySelect) citySelect.addEventListener("change", refreshTheatres);
  if (theatreSelect) theatreSelect.addEventListener("change", refreshBookedSeats);
  showTimeInputs.forEach((r) => r.addEventListener("change", refreshBookedSeats));
  seatBoxes.forEach((b) => b.addEventListener("change", updateSummary));

  form.addEventListener("submit", (e) => {
    if (!seatBoxes.some((b) => b.checked && !b.disabled)) {
      e.preventDefault();
      alert("Please select at least one available seat.");
    }
  });

  updateSummary();
});

// Grab Your Snacks interactive +/- quantity & subtotal calculator
document.addEventListener("DOMContentLoaded", () => {
  const snacksForm = document.getElementById("snacksForm");
  if (!snacksForm) return;

  const ticketSubtotal = Number(snacksForm.dataset.ticketSubtotal || 0);
  const cards = [...snacksForm.querySelectorAll("[data-snack-card]")];
  const listEl = document.getElementById("selectedSnacksList");
  const snackSubEl = document.getElementById("snackSubtotal");
  const finalTotalEl = document.getElementById("finalTotal");

  function refreshSnacksSummary() {
    let snackTotal = 0;
    const chosen = [];

    cards.forEach((card) => {
      const id = card.dataset.snackId;
      const name = card.dataset.snackName;
      const price = Number(card.dataset.snackPrice || 0);
      const input = document.getElementById(`input_${id}`);
      const display = document.getElementById(`display_${id}`);
      const qty = Math.max(0, Math.min(20, Number(input?.value || 0)));
      if (input) input.value = qty;
      if (display) display.textContent = qty;
      card.classList.toggle("has-items", qty > 0);
      if (qty > 0) {
        snackTotal += qty * price;
        chosen.push(`${name} × ${qty} (₹${(qty * price).toLocaleString("en-IN")})`);
      }
    });

    if (snackSubEl) snackSubEl.textContent = "₹" + snackTotal.toLocaleString("en-IN");
    if (finalTotalEl) finalTotalEl.textContent = "₹" + (ticketSubtotal + snackTotal).toLocaleString("en-IN");
    if (listEl) {
      if (chosen.length) {
        listEl.innerHTML = chosen
          .map((txt) => `<span class="selected-seat-pill">${txt}</span>`)
          .join("");
      } else {
        listEl.textContent = "No snacks selected yet (optional)";
      }
    }
  }

  snacksForm.querySelectorAll("[data-qty-plus]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.dataset.qtyPlus;
      const input = document.getElementById(`input_${id}`);
      if (!input) return;
      input.value = Math.min(20, Number(input.value || 0) + 1);
      refreshSnacksSummary();
    });
  });

  snacksForm.querySelectorAll("[data-qty-minus]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.dataset.qtyMinus;
      const input = document.getElementById(`input_${id}`);
      if (!input) return;
      input.value = Math.max(0, Number(input.value || 0) - 1);
      refreshSnacksSummary();
    });
  });

  refreshSnacksSummary();
});
