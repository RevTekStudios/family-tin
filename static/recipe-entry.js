const recipeForm = document.querySelector("[data-recipe-entry]");
const find = selector => recipeForm.querySelector(selector);
const fields = recipeForm.elements;
const options = find(".recipe-entry-options");
const heading = find("[data-guide-heading]");
const ingredientGuide = find("[data-guide-ingredients]");
const directionGuide = find("[data-guide-directions]");
const navigation = find("[data-guide-nav]");
const back = find("[data-guide-back]");
const next = find("[data-guide-next]");
const save = find("[data-recipe-save]");
const amount = find("[data-ingredient-amount]");
const unit = find("[data-ingredient-unit]");
const ingredient = find("[data-ingredient-name]");
const suggestions = find(".ingredient-suggestions");
const remember = find("[data-remember-ingredient]");
const rememberCheck = remember.querySelector("input");
const ingredientList = find(".guided-ingredient-list");
const ingredientStatus = find("[data-ingredient-status]");
const priorIngredients = find("[data-existing-ingredients]");
const directionStatus = find("[data-direction-status]");
const saved = JSON.parse(recipeForm.dataset.savedIngredients);
const sectionsByStep = [["identity"], [], ["attachments", "directions", "details"]];
const stepNames = ["Name and source", "Ingredients", "Directions and details"];
let catalog = [];
let guided = false;
let step = 0;
let originalIngredients = fields.ingredients.value;
let entries = [];
let editing = null;

function clean(value) {
  return value.trim().replace(/\s+/g, " ");
}

function ingredientKey(value) {
  return clean(value).toLowerCase();
}

function updateSuggestions() {
  const query = ingredientKey(ingredient.value);
  const known = [...new Set([...saved, ...catalog, ...entries.filter(entry => entry.remember).map(entry => entry.name)])];
  const matches = known.filter(name => ingredientKey(name).includes(query));
  const exactMatch = matches.some(name => ingredientKey(name) === query);
  const prefixes = matches.filter(name => ingredientKey(name).startsWith(query));
  const contained = matches.filter(name => !ingredientKey(name).startsWith(query));
  suggestions.replaceChildren();
  if (query) {
    for (const name of [...prefixes, ...contained].slice(0, 8)) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "secondary";
      button.textContent = name;
      button.addEventListener("click", () => {
        ingredient.value = name;
        ingredient.focus();
        updateSuggestions();
      });
      suggestions.append(button);
    }
  }
  suggestions.hidden = !suggestions.childElementCount || exactMatch;
  remember.hidden = !query || exactMatch;
}

function ingredientLine(entry) {
  return [entry.amount, entry.unit, entry.name].filter(Boolean).join(" ");
}

function syncIngredients() {
  fields.ingredients.value = [originalIngredients.trim(), ...entries.map(ingredientLine)].filter(Boolean).join("\n");
  fields.remembered_ingredients.value = JSON.stringify(entries.filter(entry => entry.remember).map(entry => entry.name));
}

function renderIngredients() {
  priorIngredients.hidden = !originalIngredients.trim();
  priorIngredients.textContent = originalIngredients.trim();
  ingredientList.hidden = !entries.length;
  ingredientList.replaceChildren();
  entries.forEach((entry, index) => {
    const row = document.createElement("li");
    const label = document.createElement("span");
    label.textContent = ingredientLine(entry);
    const actions = document.createElement("div");
    actions.className = "ingredient-row-actions";
    for (const [command, action] of [
      ["Edit", () => {
        editing = entry;
        amount.value = entry.amount;
        unit.value = entry.unit;
        ingredient.value = entry.name;
        rememberCheck.checked = entry.remember;
        find("[data-add-ingredient]").textContent = "Update ingredient";
        updateSuggestions();
        amount.focus();
      }],
      ["Remove", () => {
        entries.splice(index, 1);
        if (editing === entry) clearIngredientEditor();
        syncIngredients();
        renderIngredients();
        ingredientStatus.textContent = `${entry.name} removed.`;
        find("[data-add-ingredient]").focus();
      }],
    ]) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "secondary";
      button.textContent = command === "Edit" ? "✎" : "−";
      button.setAttribute("aria-label", `${command} ${entry.name}`);
      button.title = command;
      button.addEventListener("click", action);
      actions.append(button);
    }
    const items = document.createElement("div");
    items.append(label, actions);
    row.append(items);
    ingredientList.append(row);
  });
}

function clearIngredientEditor() {
  editing = null;
  amount.value = "";
  unit.value = "";
  ingredient.value = "";
  rememberCheck.checked = false;
  find("[data-add-ingredient]").textContent = "Add ingredient";
  updateSuggestions();
}

function addIngredient() {
  const name = clean(ingredient.value);
  if (!name) {
    ingredientStatus.textContent = "Enter an ingredient name.";
    ingredient.focus();
    return false;
  }
  if (!editing && entries.length === 100) {
    ingredientStatus.textContent = "Guided entry supports up to 100 ingredient lines. Use manual entry for more.";
    return false;
  }
  const entry = {
    name,
    amount: clean(amount.value),
    unit: unit.value,
    remember: rememberCheck.checked && (!remember.hidden || editing?.remember),
  };
  const others = entries.filter(item => item !== editing);
  if ([originalIngredients.trim(), ...others.map(ingredientLine), ingredientLine(entry)].join("\n").length > fields.ingredients.maxLength) {
    ingredientStatus.textContent = "This recipe’s ingredient list is too long.";
    return false;
  }
  if (editing) {
    entries[entries.indexOf(editing)] = entry;
  } else {
    entries.push(entry);
  }
  const action = editing ? "updated" : "added";
  clearIngredientEditor();
  syncIngredients();
  renderIngredients();
  ingredientStatus.textContent = `${name} ${action}.`;
  amount.focus();
  return true;
}

function showStep(focus = false) {
  for (const section of recipeForm.querySelectorAll("[data-recipe-section]")) {
    section.hidden = guided && !sectionsByStep[step].includes(section.dataset.recipeSection);
  }
  ingredientGuide.hidden = !guided || step !== 1;
  directionGuide.hidden = !guided || step !== 2;
  heading.hidden = navigation.hidden = !guided;
  back.hidden = step === 0;
  next.hidden = step === 2;
  save.hidden = guided && step !== 2;
  if (guided) {
    heading.textContent = `Step ${step + 1} of ${stepNames.length} · ${stepNames[step]}`;
    if (focus) heading.focus();
  }
}

function advance() {
  if (step === 0 && !fields.name.value.trim()) {
    fields.name.setCustomValidity("Enter a recipe name.");
    fields.name.reportValidity();
    return;
  }
  if (step === 1 && (ingredient.value.trim() || amount.value.trim() || unit.value) && !addIngredient()) return;
  step += 1;
  showStep(true);
}

function draftDirection() {
  const method = find("[data-cook-method]").value;
  const temperature = find("[data-cook-temperature]").value.trim();
  const scale = find("[data-cook-scale]").value;
  const time = clean(find("[data-cook-time]").value);
  const duration = find("[data-cook-duration]").value;
  const until = clean(find("[data-cook-until]").value).replace(/[.!?]+$/, "");
  if (!method) {
    directionStatus.textContent = "Choose a cooking method.";
    return;
  }
  if (temperature && !/^-?\d+(\.\d+)?$/.test(temperature)) {
    directionStatus.textContent = "Enter a number for the temperature, or leave it blank.";
    return;
  }
  const setting = { Bake: " in the oven", Roast: " in the oven", Broil: " under the broiler" }[method] || "";
  const temperatureText = temperature ? ` at ${temperature}${scale}` : "";
  const timeText = time ? ` for ${time} ${Number(time) === 1 ? duration.slice(0, -1) : duration}` : "";
  const untilText = until ? `${time ? " or" : ""} until ${until}` : "";
  const line = `${method}${setting}${temperatureText}${timeText}${untilText}.`;
  const updated = [fields.directions.value.trimEnd(), line].filter(Boolean).join("\n");
  if (updated.length > fields.directions.maxLength) {
    directionStatus.textContent = "Your directions are too long to add another line.";
    return;
  }
  fields.directions.value = updated;
  directionStatus.textContent = "Added to your editable directions.";
}

options.addEventListener("click", event => {
  const button = event.target.closest("[data-entry]");
  if (!button) return;
  const selected = button.dataset.entry === "guided";
  if (guided === selected) return;
  guided = selected;
  for (const control of options.querySelectorAll("button")) {
    control.setAttribute("aria-pressed", String(control === button));
  }
  showStep(true);
});
fields.name.addEventListener("input", () => fields.name.setCustomValidity(""));
fields.ingredients.addEventListener("input", () => {
  originalIngredients = fields.ingredients.value;
  entries = [];
  fields.remembered_ingredients.value = "";
  clearIngredientEditor();
  renderIngredients();
});
ingredient.addEventListener("input", () => {
  rememberCheck.checked = false;
  updateSuggestions();
});
for (const input of [amount, ingredient]) {
  input.addEventListener("keydown", event => {
    if (event.key === "Enter") {
      event.preventDefault();
      addIngredient();
    }
  });
}
find("[data-add-ingredient]").addEventListener("click", addIngredient);
find("[data-draft-direction]").addEventListener("click", draftDirection);
back.addEventListener("click", () => {
  step -= 1;
  showStep(true);
});
next.addEventListener("click", advance);
recipeForm.addEventListener("submit", event => {
  if (guided && step < 2) {
    event.preventDefault();
    advance();
  }
});
options.hidden = false;
renderIngredients();

fetch(recipeForm.dataset.ingredientCatalog)
  .then(response => response.ok ? response.json() : [])
  .then(items => {
    catalog = items;
    updateSuggestions();
  })
  .catch(() => {
    // Free entry and previously saved ingredients still work.
  });
