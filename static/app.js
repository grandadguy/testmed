const app = document.querySelector("#app");
const page = document.body.dataset.page;

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function formatDate(value) {
  if (!value) return "—";
  return new Date(value).toLocaleString("fr-FR", {
    dateStyle: "short",
    timeStyle: "short",
  });
}

function formatNumber(value) {
  return Number(value).toLocaleString("fr-FR");
}

async function api(path, options = {}) {
  const settings = { ...options, headers: { ...(options.headers || {}) } };
  if (settings.body && typeof settings.body !== "string") {
    settings.headers["Content-Type"] = "application/json";
    settings.body = JSON.stringify(settings.body);
  }
  const response = await fetch(path, settings);
  if (response.status === 401 && page !== "login") {
    window.location.href = "/login";
    throw new Error("Authentification requise.");
  }
  const payload = response.status === 204
    ? null
    : await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(payload?.error || `Erreur HTTP ${response.status}`);
  }
  return payload;
}

function renderFatal(error) {
  if (!app) return;
  app.innerHTML = `
    <section class="card error-card">
      <h1>Impossible d’afficher cette page</h1>
      <p class="error">${escapeHtml(error.message)}</p>
      <button class="primary" type="button" onclick="window.location.reload()">Réessayer</button>
    </section>`;
}

function readFileAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error("Lecture du fichier impossible."));
    reader.readAsDataURL(file);
  });
}

function openCaseDialog(existing, onSaved) {
  const dialog = document.createElement("dialog");
  dialog.className = "form-dialog";
  dialog.innerHTML = `
    <form id="case-form" class="stack">
      <div class="dialog-header">
        <h2>${existing ? "Modifier le cas" : "Nouveau cas clinique"}</h2>
        <button type="button" class="icon-button" data-close aria-label="Fermer">×</button>
      </div>
      <label>Numéro de lame physique *
        <input name="lame_number" required maxlength="80" value="${escapeHtml(existing?.lame_number)}" placeholder="Ex. L-2026-001">
      </label>
      <label>Référence patient pseudonymisée
        <input name="patient_reference" maxlength="120" value="${escapeHtml(existing?.patient_reference)}" placeholder="Ex. PAT-042">
      </label>
      <label>Contexte clinique
        <textarea name="clinical_context" rows="3">${escapeHtml(existing?.clinical_context)}</textarea>
      </label>
      <label>Diagnostic ou hypothèse
        <textarea name="diagnosis" rows="3">${escapeHtml(existing?.diagnosis)}</textarea>
      </label>
      <label>Notes
        <textarea name="notes" rows="3">${escapeHtml(existing?.notes)}</textarea>
      </label>
      <p class="error" data-error role="alert"></p>
      <div class="form-actions">
        <button type="button" class="secondary" data-close>Annuler</button>
        <button type="submit" class="primary">${existing ? "Enregistrer" : "Créer le cas"}</button>
      </div>
    </form>`;
  document.body.append(dialog);
  const form = dialog.querySelector("#case-form");
  dialog.querySelectorAll("[data-close]").forEach((button) => {
    button.addEventListener("click", () => dialog.close());
  });
  dialog.addEventListener("close", () => dialog.remove());
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const errorElement = form.querySelector("[data-error]");
    errorElement.textContent = "";
    const submitButton = form.querySelector("button[type=submit]");
    submitButton.disabled = true;
    const data = Object.fromEntries(new FormData(form));
    try {
      const saved = await api(existing ? `/api/cases/${existing.id}` : "/api/cases", {
        method: existing ? "PATCH" : "POST",
        body: data,
      });
      dialog.close();
      await onSaved(saved);
    } catch (error) {
      errorElement.textContent = error.message;
    } finally {
      submitButton.disabled = false;
    }
  });
  dialog.showModal();
}

async function renderCases() {
  app.innerHTML = `
    <section class="page-header">
      <div>
        <p class="eyebrow">Suivi des frottis sanguins</p>
        <h1>Cas et lames</h1>
        <p class="muted">Chaque lame physique est identifiée par un numéro unique.</p>
      </div>
      <button id="new-case-button" class="primary" type="button">＋ Nouveau cas</button>
    </section>
    <section class="card">
      <form id="search-form" class="search-row">
        <input id="search-input" type="search" placeholder="Rechercher une lame, un patient ou un diagnostic" aria-label="Rechercher">
        <button class="secondary" type="submit">Rechercher</button>
      </form>
      <div id="cases-content"><p class="muted">Chargement…</p></div>
    </section>`;
  const content = app.querySelector("#cases-content");
  let query = "";

  async function loadCases() {
    const cases = await api(`/api/cases?q=${encodeURIComponent(query)}`);
    if (!cases.length) {
      content.innerHTML = '<p class="empty-state">Aucun cas ne correspond à cette recherche.</p>';
      return;
    }
    content.innerHTML = `
      <div class="table-wrapper">
        <table>
          <thead>
            <tr>
              <th>Lame</th>
              <th>Patient</th>
              <th>Diagnostic / hypothèse</th>
              <th>Images XN</th>
              <th>Compteurs</th>
              <th>Créé le</th>
            </tr>
          </thead>
          <tbody>
            ${cases.map((item) => `
              <tr>
                <td><a class="lame-link" href="/cases/${item.id}">${escapeHtml(item.lame_number)}</a></td>
                <td>${escapeHtml(item.patient_reference || "—")}</td>
                <td>${escapeHtml(item.diagnosis || "—")}</td>
                <td><span class="badge">${item.image_count}</span></td>
                <td><span class="badge">${item.count_count}</span></td>
                <td>${formatDate(item.created_at)}</td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>`;
  }

  app.querySelector("#new-case-button").addEventListener("click", () => {
    openCaseDialog(null, loadCases);
  });
  app.querySelector("#search-form").addEventListener("submit", (event) => {
    event.preventDefault();
    query = app.querySelector("#search-input").value;
    loadCases().catch((error) => { content.innerHTML = `<p class="error">${escapeHtml(error.message)}</p>`; });
  });
  await loadCases();
}

function imageCard(image) {
  return `
    <article class="image-card">
      <img src="${escapeHtml(image.url)}" alt="${escapeHtml(image.title)}" loading="lazy">
      <div class="image-card-body">
        <strong>${escapeHtml(image.title)}</strong>
        <small>${formatDate(image.created_at)}</small>
        <button class="danger link-button" type="button" data-delete-image="${image.id}">Supprimer</button>
      </div>
    </article>`;
}

function countCard(count) {
  return `
    <article class="count-card">
      <div class="section-header">
        <div>
          <h3>${escapeHtml(count.template_name)}</h3>
          <small>${formatDate(count.created_at)}</small>
        </div>
        <button class="danger link-button" type="button" data-delete-count="${count.id}">Supprimer</button>
      </div>
      <dl class="value-list">
        ${count.fields.map((field) => `
          <div><dt>${escapeHtml(field.label)}</dt><dd>${formatNumber(count.values[field.key] ?? 0)}</dd></div>
        `).join("")}
      </dl>
    </article>`;
}

async function renderCase(caseId) {
  const [caseData, templates] = await Promise.all([
    api(`/api/cases/${caseId}`),
    api("/api/count-templates"),
  ]);
  app.innerHTML = `
    <section class="page-header">
      <div>
        <a class="back-link" href="/cases">← Tous les cas</a>
        <h1>Lame ${escapeHtml(caseData.lame_number)}</h1>
        <p class="muted">Créé le ${formatDate(caseData.created_at)}</p>
      </div>
      <div class="header-actions">
        <button id="edit-case-button" class="secondary" type="button">Modifier</button>
        <button id="delete-case-button" class="danger" type="button">Supprimer le cas</button>
      </div>
    </section>
    <section class="card">
      <div class="section-header"><h2>Informations cliniques</h2></div>
      <dl class="details-list">
        <div><dt>Référence patient</dt><dd>${escapeHtml(caseData.patient_reference || "—")}</dd></div>
        <div><dt>Contexte clinique</dt><dd>${escapeHtml(caseData.clinical_context || "—")}</dd></div>
        <div><dt>Diagnostic / hypothèse</dt><dd>${escapeHtml(caseData.diagnosis || "—")}</dd></div>
        <div><dt>Notes</dt><dd>${escapeHtml(caseData.notes || "—")}</dd></div>
      </dl>
    </section>
    <section class="card">
      <div class="section-header">
        <div><h2>Graphiques de l’automate XN</h2><p class="muted">Images PNG, JPEG, GIF ou WebP, 5 Mo maximum.</p></div>
        <span class="badge">${caseData.images.length}</span>
      </div>
      <form id="image-form" class="image-form">
        <label>Titre
          <input name="title" maxlength="160" placeholder="Ex. Scattergramme WBC/BASO" required>
        </label>
        <label>Fichier image
          <input name="image" type="file" accept="image/png,image/jpeg,image/gif,image/webp" required>
        </label>
        <button class="primary" type="submit">Ajouter l’image</button>
        <p class="error" data-image-error role="alert"></p>
      </form>
      ${caseData.images.length ? `<div class="image-grid">${caseData.images.map(imageCard).join("")}</div>` : '<p class="empty-state">Aucun graphique XN associé à cette lame.</p>'}
    </section>
    <section class="card">
      <div class="section-header"><div><h2>Compteurs cellulaires</h2><p class="muted">Les champs sont définis par les modèles administrateur.</p></div></div>
      ${templates.length ? `
        <form id="count-form" class="count-form">
          <label>Modèle de compteur
            <select name="template_id" required>
              ${templates.map((template) => `<option value="${template.id}">${escapeHtml(template.name)}</option>`).join("")}
            </select>
          </label>
          <div id="count-fields" class="field-grid"></div>
          <p class="error" data-count-error role="alert"></p>
          <button class="primary" type="submit">Enregistrer le compteur</button>
        </form>` : '<p class="empty-state">Créez d’abord un modèle dans la page Modèles de compteur.</p>'}
      <div class="counts-list">
        ${caseData.counts.length ? caseData.counts.map(countCard).join("") : '<p class="empty-state">Aucun compteur enregistré pour ce cas.</p>'}
      </div>
    </section>`;

  app.querySelector("#edit-case-button").addEventListener("click", () => {
    openCaseDialog(caseData, () => renderCase(caseId));
  });
  app.querySelector("#delete-case-button").addEventListener("click", async () => {
    if (!window.confirm(`Supprimer définitivement le cas de la lame ${caseData.lame_number} ?`)) return;
    try {
      await api(`/api/cases/${caseId}`, { method: "DELETE" });
      window.location.href = "/cases";
    } catch (error) {
      window.alert(error.message);
    }
  });

  const imageForm = app.querySelector("#image-form");
  imageForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const errorElement = imageForm.querySelector("[data-image-error]");
    errorElement.textContent = "";
    const file = imageForm.elements.image.files[0];
    const submitButton = imageForm.querySelector("button[type=submit]");
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) {
      errorElement.textContent = "L’image doit faire moins de 5 Mo.";
      return;
    }
    submitButton.disabled = true;
    try {
      const dataUrl = await readFileAsDataUrl(file);
      await api(`/api/cases/${caseId}/images`, {
        method: "POST",
        body: {
          title: imageForm.elements.title.value,
          content_type: file.type,
          data_base64: dataUrl,
        },
      });
      await renderCase(caseId);
    } catch (error) {
      errorElement.textContent = error.message;
      submitButton.disabled = false;
    }
  });
  app.querySelectorAll("[data-delete-image]").forEach((button) => {
    button.addEventListener("click", async () => {
      if (!window.confirm("Supprimer cette image ?")) return;
      try {
        await api(`/api/images/${button.dataset.deleteImage}`, { method: "DELETE" });
        await renderCase(caseId);
      } catch (error) {
        window.alert(error.message);
      }
    });
  });

  const countForm = app.querySelector("#count-form");
  if (countForm) {
    const fieldsContainer = app.querySelector("#count-fields");
    const selectedTemplate = () => templates.find((template) => template.id === Number(countForm.elements.template_id.value));
    const renderCountFields = () => {
      const template = selectedTemplate();
      fieldsContainer.innerHTML = template.fields.map((field) => `
        <label>${escapeHtml(field.label)}
          <input name="${escapeHtml(field.key)}" type="number" min="0" step="any" required>
        </label>`).join("");
    };
    countForm.elements.template_id.addEventListener("change", renderCountFields);
    renderCountFields();
    countForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const template = selectedTemplate();
      const values = {};
      template.fields.forEach((field) => {
        values[field.key] = Number(countForm.elements[field.key].value);
      });
      const errorElement = countForm.querySelector("[data-count-error]");
      errorElement.textContent = "";
      const submitButton = countForm.querySelector("button[type=submit]");
      submitButton.disabled = true;
      try {
        await api(`/api/cases/${caseId}/counts`, {
          method: "POST",
          body: { template_id: template.id, values },
        });
        await renderCase(caseId);
      } catch (error) {
        errorElement.textContent = error.message;
        submitButton.disabled = false;
      }
    });
  }

  app.querySelectorAll("[data-delete-count]").forEach((button) => {
    button.addEventListener("click", async () => {
      if (!window.confirm("Supprimer ce compteur cellulaire ?")) return;
      try {
        await api(`/api/counts/${button.dataset.deleteCount}`, { method: "DELETE" });
        await renderCase(caseId);
      } catch (error) {
        window.alert(error.message);
      }
    });
  });
}

async function renderCounters() {
  const templates = await api("/api/count-templates");
  app.innerHTML = `
    <section class="page-header">
      <div>
        <p class="eyebrow">Paramétrage administrateur</p>
        <h1>Modèles de compteur</h1>
        <p class="muted">Définissez les cellules demandées pour chaque type de numération.</p>
      </div>
    </section>
    <div class="two-column-layout">
      <section class="card">
        <div class="section-header"><h2>Modèles existants</h2><span class="badge">${templates.length}</span></div>
        <div class="template-list">
          ${templates.map((template) => `
            <article class="template-card">
              <h3>${escapeHtml(template.name)}</h3>
              <div class="badge-list">${template.fields.map((field) => `<span class="badge">${escapeHtml(field.label)}</span>`).join("")}</div>
            </article>`).join("")}
        </div>
      </section>
      <section class="card">
        <div class="section-header"><h2>Nouveau modèle</h2></div>
        <form id="template-form" class="stack">
          <label>Nom du modèle
            <input name="name" required maxlength="120" placeholder="Ex. Formule leucocytaire avancée">
          </label>
          <label>Cellules à compter
            <textarea name="fields" rows="8" required placeholder="Une cellule par ligne&#10;Blastes&#10;Neutrophiles&#10;Lymphocytes"></textarea>
            <small>Un libellé par ligne, entre 1 et 30 cellules.</small>
          </label>
          <p class="error" data-template-error role="alert"></p>
          <button class="primary" type="submit">Créer le modèle</button>
        </form>
      </section>
    </div>`;
  const form = app.querySelector("#template-form");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const errorElement = form.querySelector("[data-template-error]");
    errorElement.textContent = "";
    const fields = form.elements.fields.value
      .split("\n")
      .map((label) => label.trim())
      .filter(Boolean);
    const submitButton = form.querySelector("button[type=submit]");
    submitButton.disabled = true;
    try {
      await api("/api/count-templates", {
        method: "POST",
        body: { name: form.elements.name.value, fields },
      });
      await renderCounters();
    } catch (error) {
      errorElement.textContent = error.message;
      submitButton.disabled = false;
    }
  });
}

async function initializeApplication() {
  try {
    await api("/api/me");
  } catch (error) {
    renderFatal(error);
    return;
  }
  document.querySelector("#logout-button")?.addEventListener("click", async () => {
    await api("/api/logout", { method: "POST" });
    window.location.href = "/login";
  });
  try {
    if (page === "cases") await renderCases();
    if (page === "case") await renderCase(Number(document.body.dataset.caseId));
    if (page === "counters") await renderCounters();
  } catch (error) {
    renderFatal(error);
  }
}

if (page === "login") {
  const form = document.querySelector("#login-form");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const errorElement = document.querySelector("#login-error");
    errorElement.textContent = "";
    const submitButton = form.querySelector("button[type=submit]");
    submitButton.disabled = true;
    try {
      await api("/api/login", {
        method: "POST",
        body: Object.fromEntries(new FormData(form)),
      });
      window.location.href = "/cases";
    } catch (error) {
      errorElement.textContent = error.message;
      submitButton.disabled = false;
    }
  });
} else {
  initializeApplication();
}
