const paths = {
  home: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  tasks: '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V2m6 2V2M9 10h6m-6 4h6m-6 4h4"/>',
  reports: '<path d="M6 3h8l4 4v14H6zM14 3v5h4M9 16v2m3-5v5m3-7v7"/>',
  data: '<path d="M12 15V3m-4 4 4-4 4 4M4 14v6h16v-6"/>',
  knowledge: '<path d="M4 5a2 2 0 0 1 2-2h14v17H6a2 2 0 0 1-2-2zm0 12a2 2 0 0 1 2-2h14M8 7h8m-8 4h5"/>',
  arrow: '<path d="M4 12h16m-6-6 6 6-6 6"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  spark: '<path d="M12 2.5 14.5 9l7 3-7 3-2.5 6.5L9.5 15l-7-3 7-3 2.5-6.5ZM20 2v5m-2.5-2.5h5"/>',
  revenue: '<path d="M12 3v18m5-14H9a2.5 2.5 0 0 0 0 5h6a2.5 2.5 0 0 1 0 5H7"/>',
  orders: '<path d="M3 8 12 3l9 5v9l-9 5-9-5V8Zm0 0 9 5 9-5m-9 5v9M7.5 5.5l9 5"/>',
  refunds: '<path d="m8 5-5 5 5 5m-5-5h11a5 5 0 0 1 0 10h-2"/>',
  rate: '<path d="M5 19 19 5"/><circle cx="7" cy="7" r="2.7"/><circle cx="17" cy="17" r="2.7"/>',
  calendar: '<rect x="4" y="5" width="16" height="15" rx="2"/><path d="M8 3v4m8-4v4M4 10h16"/>',
  download: '<path d="M12 3v12m-4-4 4 4 4-4M4 16v5h16v-5"/>',
  check: '<path d="m5 12 4 4L19 6"/>'
};

export function icon(name: keyof typeof paths, width = 18): string {
  return `<svg aria-hidden="true" width="${width}" height="${width}" viewBox="0 0 24 24" fill="none"
    stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${paths[name]}</svg>`;
}
