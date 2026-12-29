/** Reads the file of the state's single window: JSON as it is, or a sheet saved as CSV with a row of headings. */

/** One CSV text as rows of cells; quoted cells may hold commas, quotes and line breaks. */
export function csvCells(text: string): string[][] {
  const rows: string[][] = [[]];
  let cell = '', quoted = false;
  const end = () => { rows[rows.length - 1].push(cell.trim()); cell = ''; };
  const src = text.replace(/^\uFEFF/, '');
  for (let i = 0; i < src.length; i++) {
    const c = src[i];
    if (quoted) {
      if (c === '"' && src[i + 1] === '"') { cell += '"'; i++; }
      else if (c === '"') quoted = false;
      else cell += c;
    } else if (c === '"') quoted = true;
    else if (c === ',') end();
    else if (c === '\n' || c === '\r') { if (c === '\r' && src[i + 1] === '\n') i++; end(); rows.push([]); }
    else cell += c;
  }
  end();
  return rows.filter((r) => r.some((x) => x));
}

const NUMBERS = ['areaSqft', 'units', 'roadWidthFt'];
/** The columns of the file, by name; the page says them too. */
export const WINDOW_COLUMNS = ['windowRef', 'tradeCode', 'tradeName', 'applicant', 'mobile', 'propertyNumber', 'tenure', 'areaSqft', 'units', 'roadWidthFt', 'kind', 'scale', 'udyamNo', 'startupNo'];
const NEEDED = ['windowRef', 'tradeCode', 'tradeName', 'applicant', 'mobile', 'propertyNumber'];
/** What each column holds, for the officer who prepares the file. */
export const WINDOW_GUIDE: { name: string; text: string }[] = [
  { name: 'windowRef', text: 'The state’s number of the application' }, { name: 'tradeCode', text: 'The code of the trade, shown on the page Trades and classes' }, { name: 'tradeName', text: 'Name of the trade' },
  { name: 'applicant', text: 'Name of the applicant' }, { name: 'mobile', text: 'Ten digits' }, { name: 'propertyNumber', text: 'The property tax number' },
  { name: 'tenure', text: 'OWN or RENT. Left empty, it is OWN' }, { name: 'areaSqft', text: 'Area in sq ft, for trades charged by area' }, { name: 'units', text: 'Beds, rooms or such, for trades charged by number' },
  { name: 'roadWidthFt', text: 'Width of the road in feet, where the fee depends on it' }, { name: 'kind', text: 'Kind of enterprise' }, { name: 'scale', text: 'Size of the enterprise' },
  { name: 'udyamNo', text: 'Udyam number, if there is one' }, { name: 'startupNo', text: 'Startup India number, if there is one' },
];
export const windowNeeds = (name: string): boolean => NEEDED.includes(name);

const nameOf = (heading: string): string => {
  const plain = heading.toLowerCase().replace(/[^a-z0-9]/g, '');
  return WINDOW_COLUMNS.find((c) => c.toLowerCase() === plain) ?? heading;
};

/** The rows to send, or a sentence on why the file cannot be read. */
export function windowRows(text: string): Record<string, unknown>[] | string {
  const src = text.trim().replace(/^\uFEFF/, '');
  if (!src) return 'The file is empty.';
  if (/^[[{]/.test(src)) {
    try {
      const read = JSON.parse(src);
      const rows = Array.isArray(read) ? read : read.rows;
      return Array.isArray(rows) && rows.length ? rows : 'The file holds no applications.';
    } catch {
      return 'The file is not complete, or not from the single window. Download it again.';
    }
  }
  const [heads, ...body] = csvCells(src);
  const names = heads.map(nameOf);
  const missing = NEEDED.filter((n) => !names.includes(n));
  if (missing.length) return `The first row has to name the columns. Missing: ${missing.join(', ')}.`;
  if (!body.length) return 'The file holds no applications.';
  return body.map((r) => Object.fromEntries(names.map((n, i) => [n, NUMBERS.includes(n) ? Number(r[i] || 0) : r[i] || null] as [string, unknown]).filter(([, v]) => v !== null)));
}
