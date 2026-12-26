/**
 * What a drawn thing on the City Map says about itself. A property, a connection or a licence is looked up on the server when it is clicked;
 * a planning case, a protected area, a plot of a layout or a parking place already carries its facts, so they are shown from there.
 */
export interface GisDrawn {
  id: string;
  kind: string;
  title: string;
  facts: { label: string; value: string }[];
  approximate: boolean;
  open: { label: string; path: string[]; query?: { [key: string]: string | number } } | null;
}

type Fact = [key: string, en: string, te: string];
interface Shape { kind: [string, string] | ((p: any) => string); facts: Fact[]; open?: (p: any, at: { lat: number; lng: number }, te: boolean) => GisDrawn['open'] }

const page = (en: string, te: string, path: (p: any) => string[], query?: (p: any) => { [key: string]: string | number }) =>
  (p: any, _at: unknown, isTe: boolean) => ({ label: isTe ? te : en, path: path(p), ...(query ? { query: query(p) } : {}) });
/** "What may be built here", for the exact spot clicked. */
const check: Shape['open'] = (_p, at, te) => ({ label: te ? 'ఇక్కడ ఏమి కట్టవచ్చో చూడండి' : 'See what may be built here', path: ['/modules/tpl', 'check'], query: { lat: at.lat, lng: at.lng } });

const SHAPES: { [prefix: string]: Shape } = {
  'tpl-case': { kind: (p) => p.kind, facts: [['caseNo', 'Number', 'సంఖ్య'], ['with', 'Waits for', 'ఎవరి వద్ద'], ['dueOn', 'Due by', 'గడువు'], ['until', 'Permitted until', 'అనుమతి గడువు']],
    open: page('Open the case', 'కేసు తెరవండి', (p) => ['/modules/tpl', 'applications', p.caseNo]) },
  'tpl-site': { kind: (p) => p.kind, facts: [['siteNo', 'Site', 'స్థలం'], ['largest', 'Largest board', 'అతి పెద్ద బోర్డు']] },
  'tpl-area': { kind: (p) => p.kind, facts: [['limit', 'Limit', 'పరిమితి'], ['allowed', 'Allowed', 'అనుమతించేవి'], ['authority', 'Looked after by', 'బాధ్యత']], open: check },
  'tpl-road': { kind: ['Road to be widened', 'వెడల్పు చేయాల్సిన రహదారి'], facts: [['width', 'Wide now', 'ఇప్పుడు వెడల్పు'], ['planned', 'Wide in the plan', 'ప్రణాళికలో వెడల్పు']], open: check },
  'tpl-plot': { kind: (p) => p.layout, facts: [['area', 'Area', 'విస్తీర్ణం'], ['held', 'Before you buy', 'కొనే ముందు']], open: check },
  'uch-parking': { kind: (p) => p.kind, facts: [['free', 'Free now', 'ఇప్పుడు ఖాళీ'], ['bays', 'Spaces in all', 'మొత్తం స్థలాలు'], ['hours', 'Open', 'సమయం']] },
  'uch-space': { kind: (p) => p.kind, facts: [['capacity', 'Room for', 'ఎంతమందికి'], ['hours', 'Open', 'సమయం']] },
  'uch-event': { kind: (p) => p.kind, facts: [['place', 'Where', 'ఎక్కడ'], ['when', 'When', 'ఎప్పుడు'], ['crowd', 'People expected', 'అంచనా జనం'], ['stateText', 'Stands at', 'స్థితి']] },
  'uch-fine': { kind: ['Spot fine', 'జరిమానా'], facts: [['fineNo', 'Number', 'సంఖ్య'], ['place', 'Where', 'ఎక్కడ'], ['on', 'On', 'తేదీ']] },
};

const DAY = /^\d{4}-\d{2}-\d{2}$/;

/** The facts of the drawn things under a click, the most exact first (a pin before an area), at most three. */
export function drawnHere(hits: { geometry?: { type?: string }; properties?: any }[], at: { lat: number; lng: number }, te: boolean, date: (iso: string) => string): GisDrawn[] {
  const seen = new Set<string>(), out: GisDrawn[] = [];
  for (const h of [...hits].sort((a, b) => Number(b.geometry?.type === 'Point') - Number(a.geometry?.type === 'Point'))) {
    const p = h.properties || {}, id = String(p.id || ''), shape = SHAPES[id.split(':')[0]];
    if (!shape || seen.has(id)) continue;
    seen.add(id);
    out.push({
      id, title: p.name || '', kind: Array.isArray(shape.kind) ? shape.kind[te ? 1 : 0] : shape.kind(p) || '', approximate: p.approximate === true || p.approximate === 'true',
      facts: shape.facts.filter(([key]) => p[key] !== undefined && p[key] !== null && p[key] !== '' && p[key] !== 'null')
        .map(([key, en, teWord]) => ({ label: te ? teWord : en, value: DAY.test(String(p[key])) ? date(p[key]) : String(p[key]) })),
      open: shape.open?.(p, at, te) ?? null,
    });
  }
  return out.slice(0, 3);
}
