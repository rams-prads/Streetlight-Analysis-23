import { TplShape } from '../../../core/models/tpl.model';

/** A width nobody has measured is still drawn, as a lane. */
export function metresWide(width: number | null | undefined): number {
  return width || 4;
}

/** What a hover says about a thing on the planning map, in one line. */
export function hoverText(f: TplShape, te = false): string {
  const about = f.approximate ? (te ? ' (సుమారు)' : ' (approximate)') : '', m = (v: number) => `${Number(v.toFixed(1))} ${te ? 'మీ.' : 'm'}`;
  if (f.layer === 'PLOT') return (te && f.nameTe) || f.name || '';
  if (f.label) return f.label;
  if (f.areaNo) return `${f.name}${f.limitM ? `: ${te ? 'పరిమితి' : 'limit of'} ${m(f.limitM)}` : ''}${about}`;
  if (f.layer === 'ROAD') {
    const wide = f.widthM ? `${m(f.widthM)} ${te ? 'వెడల్పు' : 'wide'}` : te ? 'వెడల్పు తెలియదు' : 'width not known';
    return `${f.name || (te ? 'రోడ్డు' : 'Road')}: ${wide}${(f.plannedWidthM || 0) > (f.widthM || 0) ? `, ${te ? 'ప్రణాళికలో' : 'planned'} ${m(f.plannedWidthM!)}` : ''}${about}`;
  }
  return `${f.kindName || f.name || ''}${f.name && f.kindName && f.name !== f.kindName ? `, ${f.name}` : ''}${about}`;
}
