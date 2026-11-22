// Example screen type: one item's page, routed by its id, so it opens for every item in the seed, not only the one
// a recording shows.
bench.screen({
  id: 'item', path: '/items/:id', title: 'Item',
  render(root, params) {
    const { esc, state } = bench;
    const item = (state.items || []).find((i) => i.id === params.id);
    root.innerHTML = item
      ? `<h1>${esc(item.name)}</h1><p>Status: ${esc(item.status)}</p><p><a href="/" data-nav>Back to items</a></p>`
      : '<h1>Item not found</h1><p><a href="/" data-nav>Back to items</a></p>';
  },
});
