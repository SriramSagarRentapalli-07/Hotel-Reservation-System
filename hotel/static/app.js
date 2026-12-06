"use strict";

const byId = (id) => document.getElementById(id);
const apiRoot = "/api/v1";
const state = { user: null, csrf: "", search: null };
const money = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
const price = (paise) => money.format(paise / 100);
const label = (value) => value.replaceAll("_", " ");

async function api(path, method = "GET", body) {
  const headers = { Accept: "application/json" };
  if (method !== "GET") headers["X-CSRF-Token"] = state.csrf;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(apiRoot + path, {
    method, headers, body: body === undefined ? undefined : JSON.stringify(body),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "The request failed.");
  return result;
}

function message(id, text, isError = false) {
  byId(id).textContent = text;
  byId(id).dataset.error = isError;
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function action(text, task, feedback) {
  const button = element("button", text, "secondary");
  button.type = "button";
  button.addEventListener("click", () => perform(button, task, feedback));
  return button;
}

async function perform(button, task, feedback) {
  if (button) button.disabled = true;
  try {
    await task();
  } catch (error) {
    message(feedback, error.message, true);
  } finally {
    if (button) button.disabled = false;
  }
}

function bindForm(id, task, feedback) {
  const form = byId(id);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(form));
    perform(event.submitter, () => task(fields, form), feedback);
  });
}

async function showRooms() {
  const search = state.search;
  if (!search) return;
  const result = await api("/rooms?" + new URLSearchParams(search));
  if (state.search !== search) return;
  const container = byId("room-results");
  container.replaceChildren();
  const count = result.rooms.length;
  message("room-message", count ? count + " available · " + search.check_in + " to " + search.check_out
    : "No rooms match these dates and guest count.");
  for (const room of result.rooms) {
    const card = element("article", undefined, "room");
    card.append(element("h3", room.room_type + " · Room " + room.number),
      element("p", room.description + " · Up to " + room.capacity + " guests"),
      element("p", price(room.quote.nightly_rate_paise) + " per night · " + price(room.quote.total_paise) + " stay total, including demo tax"));
    if (state.user?.role === "guest") {
      card.append(action("Reserve room " + room.number, async () => {
        const booking = await api("/reservations", "POST", {
          room_id: room.id, check_in: search.check_in, check_out: search.check_out,
          guests: Number(search.guests),
        });
        await Promise.all([showRooms(), showBookings()]);
        message("booking-message", "Reservation confirmed. Reference " + booking.reference + ".");
        byId("bookings").scrollIntoView();
      }, "room-message"));
    } else if (!state.user) {
      const signIn = element("a", "Sign in to reserve");
      signIn.href = "#account";
      card.append(signIn);
    }
    container.append(card);
  }
}

async function showBookings() {
  if (!state.user) return;
  const user = state.user;
  const result = await api("/reservations");
  if (state.user !== user) return;
  const isStaff = user.role === "receptionist";
  const container = byId("booking-results");
  container.replaceChildren();
  if (!result.reservations.length) container.append(element("p", "No reservations yet."));
  for (const booking of result.reservations) {
    const row = element("article", undefined, "record");
    row.append(element("h3", booking.reference + " · " + booking.room_type + " " + booking.room_number),
      element("p", booking.check_in + " to " + booking.check_out + " · " + booking.guests + " guest(s) · " + label(booking.status)),
      element("p", price(booking.subtotal_paise) + " room + " + price(booking.tax_paise) + " demo tax = " +
        price(booking.total_paise) + " · " + label(booking.payment_status)));
    if (isStaff) row.append(element("p", "Guest: " + booking.guest_name));
    const actions = element("div", undefined, "actions");
    const today = document.body.dataset.today;
    if (!isStaff && booking.status === "confirmed" && booking.check_in > today) {
      actions.append(action("Cancel reservation", async () => {
        if (!window.confirm("Cancel reservation " + booking.reference + "?")) return;
        await api("/reservations/" + booking.reference + "/cancel", "POST");
        await Promise.all([showBookings(), showRooms()]);
        message("booking-message", "Reservation cancelled.");
      }, "booking-message"));
    }
    if (isStaff && booking.status === "confirmed" && booking.check_in <= today && today < booking.check_out) {
      actions.append(staffAction(booking.reference, "check-in", "Check in"));
    }
    if (isStaff && booking.status === "checked_in") {
      actions.append(staffAction(booking.reference, "check-out", "Check out"));
    }
    row.append(actions);
    container.append(row);
  }
}

function staffAction(reference, transition, text) {
  return action(text, async () => {
    await api("/staff/reservations/" + reference + "/" + transition, "POST");
    await Promise.all([showBookings(), showStaffRooms(), showRooms()]);
    message("booking-message", text + " complete.");
  }, "booking-message");
}

async function showStaffRooms() {
  if (state.user?.role !== "receptionist") return;
  const user = state.user;
  const result = await api("/staff/rooms");
  if (state.user !== user) return;
  const container = byId("staff-results");
  container.replaceChildren();
  for (const room of result.rooms) {
    const row = element("article", undefined, "record");
    const field = element("label", "Status");
    const select = element("select");
    for (const status of ["ready", "cleaning", "maintenance"]) {
      const option = element("option", status);
      option.value = status;
      select.append(option);
    }
    select.value = room.status;
    field.append(select);
    row.append(element("h3", "Room " + room.number + " · " + room.room_type), field,
      action("Save room status", async () => {
        await api("/staff/rooms/" + room.id, "PATCH", { status: select.value });
        await Promise.all([showStaffRooms(), showRooms()]);
        message("staff-message", "Room " + room.number + " updated.");
      }, "staff-message"));
    container.append(row);
  }
}

async function applySession(result) {
  state.csrf = result.csrf_token;
  state.user = result.user;
  byId("guest-access").hidden = Boolean(state.user);
  byId("signed-in").hidden = !state.user;
  byId("bookings").hidden = !state.user;
  byId("staff").hidden = state.user?.role !== "receptionist";
  byId("account-name").textContent = state.user ? state.user.name + " · " + state.user.role : "";
  byId("booking-title").textContent = state.user?.role === "receptionist" ? "Front desk reservations" : "My reservations";
  for (const id of ["booking-results", "staff-results"]) byId(id).replaceChildren();
  for (const id of ["account-message", "booking-message", "staff-message"]) message(id, "");
  await Promise.all([showBookings(), showStaffRooms(), showRooms()]);
}

byId("search-form").addEventListener("input", () => {
  state.search = null;
  byId("room-results").replaceChildren();
  message("room-message", "");
});
bindForm("search-form", async (fields) => {
  state.search = fields;
  await showRooms();
}, "room-message");
bindForm("login", async (fields, form) => {
  await applySession(await api("/session", "POST", fields));
  form.reset();
  message("account-message", "Signed in.");
}, "account-message");
bindForm("register", async (fields, form) => {
  await api("/guests", "POST", fields);
  await applySession(await api("/session", "POST", { email: fields.email, password: fields.password }));
  form.reset();
  message("account-message", "Guest account created.");
}, "account-message");
byId("logout").addEventListener("click", (event) => perform(event.currentTarget, async () => {
  await applySession(await api("/session", "DELETE"));
  message("account-message", "Signed out.");
}, "account-message"));
perform(null, async () => applySession(await api("/session")), "account-message");
