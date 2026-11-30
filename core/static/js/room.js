const codeButton = document.getElementById('copyCode');
codeButton.addEventListener('click', async () => {
  try {
    await navigator.clipboard.writeText(document.getElementById('roomCode').textContent.trim());
    document.getElementById('feedback').textContent = 'Room code copied. Keep it somewhere safe.';
  } catch {
    document.getElementById('feedback').textContent = 'Select the room code above and copy it manually.';
  }
});
const items = [...document.querySelectorAll('.item-wrapper')];
const search = document.getElementById('searchInput');
const category = document.getElementById('categoryFilter');
function filterItems() {
  const query = search.value.toLowerCase().trim();
  let visible = 0;
  for (const item of items) {
    const matches = (category.value === 'all' || item.dataset.category === category.value) && item.dataset.search.toLowerCase().includes(query);
    item.hidden = !matches;
    if (matches) visible++;
  }
  document.getElementById('noResults').hidden = items.length === 0 || visible > 0;
}
search.addEventListener('input', filterItems);
category.addEventListener('change', filterItems);
const input = document.getElementById('fileInput');
function showSelection() {
  document.getElementById('selectedFiles').textContent = [...input.files].map(file => file.name).join(', ');
  const oversized = [...input.files].some(file => file.size > 20 * 1024 * 1024);
  input.setCustomValidity(oversized ? 'Each file must be 20 MB or smaller.' : '');
}
input.addEventListener('change', showSelection);
const dropzone = document.getElementById('dropzone');
for (const name of ['dragenter', 'dragover']) dropzone.addEventListener(name, event => {
  event.preventDefault(); dropzone.classList.add('dragover');
});
for (const name of ['dragleave', 'drop']) dropzone.addEventListener(name, event => {
  event.preventDefault(); dropzone.classList.remove('dragover');
});
dropzone.addEventListener('drop', event => { input.files = event.dataTransfer.files; showSelection(); });
for (const form of document.querySelectorAll('.delete-form')) form.addEventListener('submit', event => {
  if (!confirm('Permanently delete this item?')) event.preventDefault();
});
document.getElementById('uploadForm').addEventListener('submit', event => {
  if (!event.currentTarget.checkValidity()) return;
  const button = event.currentTarget.querySelector('button[type="submit"]');
  button.disabled = true; button.textContent = 'Uploading...';
});
