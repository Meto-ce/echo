let state;

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, char => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' })[char]);
}

async function api(path, options) {
  const response = await fetch(path, options);
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || 'حدث خطأ.');
  return body;
}

function render() {
  document.getElementById('version').textContent = state.inspectedVersion;
  document.getElementById('skills').textContent = state.skills.join('، ');
  document.getElementById('themes').textContent = `${state.themes} ثيمات`;
  const items = state.sections.flatMap(section => section.items);
  const done = items.filter(item => item.done).length;
  document.getElementById('doneCount').textContent = done;
  document.getElementById('totalCount').textContent = items.length;
  document.getElementById('progressBar').style.width = `${items.length ? (done / items.length * 100) : 0}%`;
  document.querySelector('.progress').setAttribute('aria-valuenow', String(items.length ? Math.round(done / items.length * 100) : 0));
  document.getElementById('meta').textContent = `46 بند · 6 أقسام · حفظ تلقائي`;

  document.getElementById('sections').innerHTML = state.sections.map(section => {
    const sectionDone = section.items.filter(item => item.done).length;
    const itemHtml = section.items.map(item => `
      <label class="item ${item.done ? 'done' : ''}">
        <input type="checkbox" data-item-id="${escapeHtml(item.id)}" ${item.done ? 'checked' : ''} aria-label="اكتمل ${escapeHtml(item.title)}">
        <span>
          <span class="item-id">${escapeHtml(item.id)}</span>
          <span class="item-title">${escapeHtml(item.title)}</span>
          ${item.description ? `<div class="description">${escapeHtml(item.description)}</div>` : ''}
        </span>
      </label>
    `).join('');
    return `
      <section class="section">
        <div class="section-head">
          <h2>${escapeHtml(section.id)} · ${escapeHtml(section.name)}</h2>
          <span class="count">${sectionDone}/${section.items.length} مكتمل</span>
        </div>
        <div class="items">${itemHtml}</div>
        <form class="add-row" data-section="${escapeHtml(section.id)}">
          <input name="title" aria-label="بند جديد في ${escapeHtml(section.name)}" placeholder="إضافة بند جديد">
          <button type="submit">إضافة عنصر</button>
        </form>
      </section>
    `;
  }).join('');

  document.querySelectorAll('[data-item-id]').forEach(input => {
    input.addEventListener('change', async event => {
      try {
        state = await api('/api/item', {
          method: 'POST',
          headers: {'Content-Type':'application/json'},
          body: JSON.stringify({ itemId: event.target.dataset.itemId, done: event.target.checked })
        });
        render();
      } catch (error) { alert(error.message); }
    });
  });

  document.querySelectorAll('.add-row').forEach(form => {
    form.addEventListener('submit', async event => {
      event.preventDefault();
      const input = form.elements.title;
      if (!input.value.trim()) return;
      try {
        state = await api('/api/add', {
          method:'POST',
          headers:{'Content-Type':'application/json'},
          body:JSON.stringify({ section:form.dataset.section, title:input.value })
        });
        render();
      } catch (error) { alert(error.message); }
    });
  });
}

document.getElementById('resetButton').addEventListener('click', async () => {
  if (!confirm('هل تريد مسح كل علامات الإنجاز؟')) return;
  try {
    state = await api('/api/reset', { method:'POST' });
    render();
  } catch (error) { alert(error.message); }
});

api('/api/state').then(value => { state = value; render(); }).catch(error => {
  document.getElementById('sections').innerHTML = `<div class="empty">${escapeHtml(error.message)}</div>`;
});
