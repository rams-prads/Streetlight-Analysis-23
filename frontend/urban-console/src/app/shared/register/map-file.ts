/** The shapes of a map file, or why it cannot be read. */
export function readShapes(text: string): { features: any[]; problem: string } {
  try {
    const x = JSON.parse(text), features = x?.type === 'FeatureCollection' ? x.features : x?.type === 'Feature' ? [x] : null;
    if (!Array.isArray(features)) return { features: [], problem: 'This is not a GeoJSON file. Ask for the layer saved as GeoJSON.' };
    if (!features.length) return { features: [], problem: 'The file has no shapes in it.' };
    const flat = (c: any): number[] => (typeof c?.[0] === 'number' ? c : flat(c?.[0] || [])), first = flat(features[0]?.geometry?.coordinates);
    if (Math.abs(first[0]) > 180 || Math.abs(first[1]) > 90) return { features: [], problem: 'The file is not in latitude and longitude (WGS 84). Save it again in that system.' };
    return { features, problem: '' };
  } catch {
    return { features: [], problem: 'This file could not be read. Choose a GeoJSON file.' };
  }
}

/** The server takes the shapes back as the collection they came in. */
export function asCollection(features: any[]): { type: 'FeatureCollection'; features: any[] } {
  return { type: 'FeatureCollection', features };
}
