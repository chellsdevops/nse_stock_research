(function () {
  document.querySelectorAll("[data-drop]").forEach(function (zone) {
    var input = zone.querySelector("input[type=file]");
    var label = zone.querySelector("[data-file-label]");
    if (!input) return;
    ["dragover", "dragenter"].forEach(function (name) {
      zone.addEventListener(name, function (event) {
        event.preventDefault();
        zone.classList.add("dropping");
      });
    });
    ["dragleave", "drop"].forEach(function (name) {
      zone.addEventListener(name, function (event) {
        event.preventDefault();
        zone.classList.remove("dropping");
      });
    });
    zone.addEventListener("drop", function (event) {
      if (!event.dataTransfer || !event.dataTransfer.files.length) return;
      input.files = event.dataTransfer.files;
      showFiles(input, label);
    });
    input.addEventListener("change", function () {
      showFiles(input, label);
    });
  });

  function showFiles(input, label) {
    if (!label || !input.files.length) return;
    if (input.files.length === 1) {
      label.textContent = input.files[0].name;
      return;
    }
    label.textContent = input.files.length + " files selected.";
  }

  var form = document.querySelector("[data-growth]");
  var out = document.querySelector("[data-growth-out]");
  if (!form || !out) return;
  var price = form.querySelector("[name=price]");
  var prior = form.getAttribute("data-prior");
  var first = form.getAttribute("data-first");
  var render = function () {
    var now = Number(price.value);
    if (!prior) {
      out.textContent = "First note. Growth is recorded from the next review.";
      return;
    }
    if (!Number.isFinite(now) || Number(prior) === 0) {
      out.textContent = "Enter a price to preview growth.";
      return;
    }
    var growth = (now / Number(prior) - 1) * 100;
    var text = "Since the previous note: " + (growth > 0 ? "+" : "") + growth.toFixed(1) + "%.";
    if (first && Number(first) !== 0 && Number(first) !== Number(prior)) {
      var total = (now / Number(first) - 1) * 100;
      text += " Since the first note: " + (total > 0 ? "+" : "") + total.toFixed(1) + "%.";
    }
    out.textContent = text;
  };
  price.addEventListener("input", render);
})();
