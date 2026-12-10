/** City Map (platform GIS) API shapes: /api/v1/gis. */

export type GisBBox = [number, number, number, number]; // minLng, minLat, maxLng, maxLat

export interface GisBasemap {
  id: string;
  title: string;
  tiles: string[];
  attribution: string;
  maxZoom: number;
  /** Drawn faded and without colour, so the city's own data stands out. */
  muted?: boolean;
  /** Drawn with light and dark swapped (a dark map made from a light one). */
  invert?: boolean;
  /** The map's look this base map belongs to: dark for the dark mode. */
  theme?: 'light' | 'dark';
}

export interface GisConfig {
  basemaps: GisBasemap[];
  extent: GisBBox | null;
  /** A citizen's own places, so the map opens on them. */
  focus: GisBBox | null;
  audience: 'staff' | 'citizen';
  modules: string[];
  hasApproximateOutlines: boolean;
  /** Platform administrators load surveyed shapes. */
  canManageShapes: boolean;
  /** May put places and licences into a verification drive from the map. */
  canPlanDrive?: boolean;
  /** May ask what is near them: visits due, licences not renewed and places that may be unlicensed. */
  canNearMe?: boolean;
  /** An inspector: their visits as a route for the day. */
  canDayPlan?: boolean;
  /** A supervisor: where each visit was reported from. */
  canWatchVisits?: boolean;
  /** The vending committee's secretary: draws zones and spots. */
  canMapVending?: boolean;
  /** An officer in the street: asks what applies where they stand. */
  canVendingHere?: boolean;
  /** The city's name, the first step of the map's breadcrumb. */
  cityName: string | null;
  /** Quick views: one tap sets the layers for a job. */
  views: GisView[];
}

export interface GisView {
  id: string;
  title: string;
  icon: string;
  layers: string[];
}

export interface GisWardSummary {
  wardId: string;
  wardNumber: number;
  wardName: string;
  zoneName: string | null;
  councillor: string | null;
  bbox: GisBBox | null;
  approximate: boolean;
  tax: { properties: number; paid: number; due: number; arrears: number; totalDue: number } | null;
  water: { connections: number; withDues: number; totalDue: number; openComplaints: number; overdueComplaints: number } | null;
  /** The ward's row of the Trade Licences report: the share of its known trades holding a licence in force. */
  trade?: GisWardTrade | null;
}

export interface GisWardTrade {
  inForce: number;
  notRenewed: number;
  suspended: number;
  likely: number;
  known: number;
  share: number | null;
  owed: number;
  goodShare: number;
  band: 'GOOD' | 'FAIR' | 'LOW' | 'NONE';
}

/** A licensed trade standing at the place clicked. */
export interface GisTrade {
  licenceNo: string;
  name: string;
  owner?: string;
  trade: string;
  status: string;
  /** IN_FORCE, RENEW_DUE, NOT_RENEWED or SUSPENDED */
  state: string;
  validTo: string | null;
  road?: string;
  approximate: boolean;
  source?: string;
}

export type GisShapeKindCode = 'WARD' | 'ZONE' | 'LOCALITY' | 'PARCEL' | 'FOOTPRINT' | 'ROAD' | 'LANDUSE' | 'PLACE';

export interface GisShapeKind {
  kind: GisShapeKindCode;
  title: string;
  layerId: string;
  /** The feature property a shape names its record by. */
  matchBy: string;
  records: number;
  surveyed: number;
  approximate: number;
  missing: number;
  lastLoadedBy: string | null;
  lastLoadedAt: string | null;
  /** A city layer, loaded on its own rather than matched to records on file. */
  open?: boolean;
}

export interface GisImportResult {
  kind: GisShapeKindCode;
  received: number;
  created: number;
  replaced: number;
  unmatched: string[];
  unmatchedCount: number;
  invalid: string[];
  invalidCount: number;
}

export interface GisLegendItem {
  label: string;
  color: string;
  shape: 'fill' | 'line' | 'circle';
}

export interface GisLayerStyle {
  type: 'fill' | 'line' | 'circle' | 'extrusion';
  color?: string;
  /** Feature property the colour follows, with a colour per value. */
  by?: string;
  colors?: { [value: string]: string };
  opacity?: number;
  outline?: string;
  width?: number;
  radius?: number;
  dash?: number[];
  /** Dash the outline of features marked approximate. */
  dashApproximate?: boolean;
  /** Small dots in place of pins, for things that stand a few metres apart. */
  dot?: boolean;
  ring?: boolean;
  labels?: boolean;
  /** Feature property holding a height in metres (3D buildings). */
  height?: string;
  /** Pin symbol for points: house, drop, alert, flag, square. */
  icon?: string;
  /** Colour of the numbered bubble points gather into when zoomed out. */
  cluster?: string;
  /** Value of `by` whose pins pulse (for example OVERDUE). */
  pulse?: string;
}

export interface GisLayer {
  id: string;
  title: string;
  group: string;
  module: string;
  geometry: 'point' | 'polygon';
  style: GisLayerStyle;
  legend: GisLegendItem[];
  description: string;
  minZoom: number;
  defaultOn: boolean;
  count: number;
  approximate: boolean;
}

export interface GisFeatureCollection {
  type: 'FeatureCollection';
  features: any[];
  count: number;
}

export interface GisSearchItem {
  kind: 'ward' | 'property' | 'connection' | 'licence' | 'vendzone';
  ref: string;
  label: string;
  subLabel: string;
  lng: number | null;
  lat: number | null;
  bbox: GisBBox | null;
  /** What is owed on a property or connection, and its payment state. */
  due?: number;
  status?: string;
}

export interface GisDues {
  totalDue: number;
  netPayable: number;
  arrears: number;
  current: number;
  advanceHeld: number;
}

export interface GisIdentify {
  lat: number;
  lng: number;
  ward: { wardId: string; wardNumber: number; wardName: string; zoneName: string } | null;
  property: any | null;
  connections: any[];
  complaints: any[];
  /** Licensed trades on the plot or within a few metres (Trade Licences staff), or the trader's own. */
  trades?: GisTrade[];
  suspects?: GisSuspect[];
  /** The road in front of the plot and the master plan's land use there. */
  site?: {
    road: { name: string | null; widthFt: number | null; approximate: boolean } | null;
    landUse: { code: string; name: string; approximate: boolean } | null;
  } | null;
  vending?: GisVending | null;
  tradesMore?: number;
  own: boolean;
}

export interface GisPlaces {
  linkEnabled: boolean;
  properties: any[];
  focus: GisBBox | null;
}

/** A place that may be trading without a licence, on the click card. */
export interface GisSuspect {
  refNo: string;
  signText: string | null;
  trade: string | null;
  score: number;
  level: 'LIKELY' | 'POSSIBLE';
  status: string;
  door: string | null;
  road: string | null;
  approximate: boolean;
}

/** What a drive over a drawn area or some wards would visit (POST /trl/drives/from-map). */
export interface GisDrivePick {
  places: number;
  lapsed: number;
  foundPlaces: number;
  foundLapsed: number;
  already: number;
  left: number;
  max: number;
  approximate: number;
  owed: number;
  month: string;
  monthLabel: string;
  driveStatus: 'PLANNING' | 'SENT';
  dueOn: string;
  byInspector: { name: string; visits: number }[];
  added: boolean;
  message: string;
}

/** One thing within reach of the officer (GET /trl/map/near). */
export interface GisNearItem {
  type: 'VISIT' | 'LAPSED' | 'SUSPECT';
  ref: string;
  name: string;
  trade: string;
  road: string | null;
  licence: boolean;
  notRenewed: boolean;
  wardNumber: number | null;
  lat: number;
  lng: number;
  distanceM: number;
  approximate: boolean;
  visitId: string | null;
  dueOn: string | null;
  mine: boolean;
  overdue: boolean;
}

/** One stop of an inspector's day (GET /trl/inspections/day-plan). */
export interface GisStop {
  order: number;
  visitId: string;
  name: string;
  ref: string;
  kindText: string;
  dueOn: string;
  overdue: boolean;
  road: string | null;
  wardNumber: number | null;
  lat: number;
  lng: number;
  approximate: boolean;
  legM: number;
  directions: string;
}

export interface GisDayPlan {
  stops: GisStop[];
  totalM: number;
  waiting: number;
  doneToday: number;
  fromMe: boolean;
}

/** One visit made, on the supervisor's map (GET /trl/inspections/visits-map). */
export interface GisVisit {
  visitId: string;
  name: string;
  ref: string;
  inspectorName: string;
  resultText: string;
  doneAt: string | null;
  status: 'ON_SITE' | 'AWAY' | 'FIRST_FIX' | 'NO_POSITION';
  statusText: string;
  distanceM: number | null;
  reason: string | null;
  placed: boolean;
  lat: number | null;
  lng: number | null;
  shopLat: number | null;
  shopLng: number | null;
}

export interface GisVisitDay {
  items: GisVisit[];
  total: number;
  skip: number;
  limit: number;
  date: string;
  made: number;
  onSite: number;
  away: number;
  firstFix: number;
  noPosition: number;
  team: { username: string; name: string }[];
}

/** What a panel asks the map to draw over its layers: a route or visit lines, and the points on them. */
export interface GisTrail {
  lines: { path: [number, number][]; tone: GisTone }[];
  points: { at: [number, number]; tone: GisTone; label?: string }[];
}

export type GisTone = 'ok' | 'warn' | 'bad' | 'quiet' | 'route';

/** The vending zone at a clicked point, and the spot there. */
export interface GisVending {
  code: string;
  name: string;
  kind: 'FREE' | 'RESTRICTED' | 'NONE';
  kindText: string;
  hours: string;
  spots: number;
  held: number;
  free: number;
  approximate: boolean;
  spot: { spot: number; state: 'HELD' | 'VACANT'; holder: string | null; goods: string | null } | null;
}

/** A zone as the drawing panel lists it (GET /trl/vending/map/zones). */
export interface GisMapZone {
  code: string;
  name: string;
  kind: 'FREE' | 'RESTRICTED' | 'NONE';
  kindText: string;
  spots: number;
  held: number;
  placed: number;
  shape: { source: string; approximate: boolean; bbox: [number, number, number, number] } | null;
}

/** What a click on the map is collecting: an area's corners, a line's corners, or one point. */
export type GisDrawShape = 'area' | 'line' | 'point';
