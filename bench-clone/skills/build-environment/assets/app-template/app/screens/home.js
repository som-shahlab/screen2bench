// Example screen. One file per screen type from the brief; cite its frames here.
bench.screen({
  id: 'home', path: '/', title: 'Items',
  render(root) {
    const { esc, state } = bench;
    root.innerHTML = `
      <h1>Items</h1>
      <table>
        <thead><tr><th scope="col">Name</th><th scope="col">Status</th><th scope="col">Action</th></tr></thead>
        <tbody>${(state.items || []).map((i) => `
          <tr><td><a href="/items/${esc(i.id)}" data-nav>${esc(i.name)}</a></td><td>${esc(i.status)}</td>
          <td><button type="button" data-id="${esc(i.id)}" ${i.status === 'done' ? 'disabled' : ''}>Mark ${esc(i.id)} done</button></td></tr>`).join('')}
        </tbody>
      </table>`;
    root.querySelectorAll('button[data-id]').forEach((b) => b.addEventListener('click', async () => {
      await bench.act({ type: 'mark_done', id: b.dataset.id });
      this.render(root);
    }));
  },
});
