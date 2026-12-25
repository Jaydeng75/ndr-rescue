const form = document.getElementById("f"), error = document.getElementById("e");
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = form.querySelector("button");
  button.disabled = true; button.textContent = "Creating the shipment…"; error.textContent = "";
  try {
    const r = await fetch("/api/demo", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(Object.fromEntries(new FormData(form)))});
    const body = await r.json();
    if (!r.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Please check the form");
    location.href = "/c/" + body.id;
  } catch (e) { error.textContent = e.message; button.disabled = false; button.textContent = "Start the chat"; }
});
