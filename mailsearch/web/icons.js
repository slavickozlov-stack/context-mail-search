const paths = {
  database: '<ellipse cx="12" cy="5" rx="8.5" ry="3"/><path d="M3.5 5v14c0 4 17 4 17 0V5M3.5 12c0 4 17 4 17 0"/>',
  search: '<circle cx="10.5" cy="10.5" r="7.5"/><path d="m16 16 5 5"/>',
  bookmark: '<path d="M6 4.5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2V21l-6-4-6 4z"/>',
  history: '<path d="M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v5l3 2"/>',
  settings: '<path d="m10 2-.7 2.4-2.3 1.3-2.4-.5-2 3.6L4.3 11v2l-1.7 2.2 2 3.6 2.4-.5 2.3 1.3L10 22h4l.7-2.4 2.3-1.3 2.4.5 2-3.6-1.7-2.2v-2l1.7-2.2-2-3.6-2.4.5-2.3-1.3L14 2z"/><circle cx="12" cy="12" r="3.3"/>',
  x: '<path d="m6 6 12 12M6 18 18 6"/>',
  sliders: '<path d="M3 7h3m5 0h10m-18 10h10m5 0h3"/><circle cx="8.5" cy="7" r="2.5"/><circle cx="15.5" cy="17" r="2.5"/>',
  sort: '<path d="M8 20V4m-4 4 4-4 4 4m4-4v16m-4-4 4 4 4-4"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  mail: '<rect x="2" y="4.5" width="20" height="15" rx="3"/><path d="m3 6 7.5 5.7a2.5 2.5 0 0 0 3 0L21 6"/>',
  attachment: '<path d="m20.7 11-8.8 8.8a6 6 0 0 1-8.5-8.5l9-9a4 4 0 0 1 5.7 5.6l-9 9a2 2 0 0 1-2.8-2.8l8.3-8.3"/>',
  document: '<path d="M6.5 2H14l5.5 5.5V20a2 2 0 0 1-2 2h-11a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2ZM14 2v6h5M8.5 12h7m-7 4h5"/>',
  all: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  refresh: '<path d="M3 10a9 9 0 0 1 16-4l2 3m0-6v6h-6m6 5a9 9 0 0 1-16 4l-2-3m0 6v-6h6"/>',
  back: '<path d="M20 12H4m7-7-7 7 7 7"/>',
  copy: '<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M15 5V4a1 1 0 0 0-1-1H5a2 2 0 0 0-2 2v9a1 1 0 0 0 1 1h1"/>',
  arrow: '<path d="M4 12h16m-7-7 7 7-7 7"/>',
}

export function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg")
  svg.setAttribute("viewBox", "0 0 24 24")
  svg.setAttribute("aria-hidden", "true")
  // Only fixed SVG shapes from this module, never archive data.
  svg.innerHTML = paths[name]
  return svg
}
