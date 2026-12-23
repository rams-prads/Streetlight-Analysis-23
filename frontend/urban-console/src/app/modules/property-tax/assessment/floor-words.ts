/** Floor numbers in words, as the assessment forms show them. */
export const FLOORS = [-2, -1, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10];

export function floorName(n: number): string {
  if (n === 0) return 'Ground floor';
  return n < 0 ? `Cellar ${-n}` : `Floor ${n}`;
}

export const sqft = (n: number | null | undefined): string => (n === null || n === undefined ? '' : `${Number(n).toLocaleString('en-IN')} sq ft`);
export const sqyd = (n: number | null | undefined): string => (n === null || n === undefined ? '' : `${Number(n).toLocaleString('en-IN')} sq yd`);
export const feet = (n: number | null | undefined): string => (n === null || n === undefined ? '' : `${Number(n).toLocaleString('en-IN')} ft`);
