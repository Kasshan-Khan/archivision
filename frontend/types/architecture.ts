export type ValueSource = "detected" | "user" | "estimated";
export type Units = "meters" | "centimeters" | "feet";
export type RoomType =
  | "living_room"
  | "bedroom"
  | "kitchen"
  | "bathroom"
  | "dining"
  | "hallway"
  | "office"
  | "balcony"
  | "garage"
  | "other";

export type ProjectStatus =
  | "created"
  | "uploaded"
  | "analyzing"
  | "analyzed"
  | "generating_3d"
  | "ready"
  | "error";

export interface ScaleInfo {
  pixels_per_meter: number;
  calibrated: boolean;
  source: ValueSource;
  reference_points_px?: [number, number][] | null;
  reference_distance?: number | null;
}

export interface ArchitecturalConfig {
  units: Units;
  wall_height: number;
  wall_thickness: number;
  floor_thickness: number;
  ceiling_height: number;
  door_height: number;
  window_height: number;
  window_sill_height: number;
  num_floors: number;
  /** Wall heights of storeys that differ from `wall_height`, by floor index. */
  floor_wall_heights: Record<string, number>;
  railing_height: number;
  roof_type: "flat" | "gable" | "hip";
  roof_pitch_deg: number;
  source: ValueSource;
}

export interface WallSegment {
  id: string;
  start: [number, number];
  end: [number, number];
  thickness: number;
  height: number;
  floor: number;
  is_exterior: boolean;
  /** A railing or low wall (parapet) closes off a balcony or terrace. */
  kind: "wall" | "railing" | "low_wall";
  confidence: number;
  source: ValueSource;
  flagged: boolean;
  flag_reason?: string | null;
}

export interface DoorElement {
  id: string;
  wall_id: string;
  position_ratio: number;
  width: number;
  height: number;
  /** Hinge at the wall's start (left) or end (right); "out" opens towards the wall's normal (-dy, dx). */
  swing_direction: "left_in" | "left_out" | "right_in" | "right_out" | "sliding" | "double";
  /** "garage" is a sectional door, "opening" a doorway without a door. */
  style: "standard" | "modern_flush" | "paneled" | "glass" | "double" | "garage" | "opening";
  floor: number;
  confidence: number;
  source: ValueSource;
  flagged: boolean;
}

export interface WindowElement {
  id: string;
  wall_id: string;
  position_ratio: number;
  width: number;
  height: number;
  sill_height: number;
  style: "casement" | "sliding" | "fixed" | "bay" | "picture";
  floor: number;
  confidence: number;
  source: ValueSource;
  flagged: boolean;
}

export interface RoomPolygon {
  id: string;
  name: string;
  room_type: RoomType;
  polygon: [number, number][];
  area_sqm: number;
  floor: number;
  confidence: number;
  source: ValueSource;
  flagged: boolean;
}

export interface StaircaseElement {
  id: string;
  polygon: [number, number][];
  floor: number;
  direction: "north" | "south" | "east" | "west";
  steps: number;
  shape: "straight" | "l_shaped" | "u_shaped" | "spiral";
  /** Which way someone turns on the way up (not for straight stairs). */
  turn: "left" | "right";
  confidence: number;
  source: ValueSource;
}

export interface ColumnElement {
  id: string;
  position: [number, number];
  /** Diameter or side length. */
  size: number;
  shape: "round" | "square";
  floor: number;
  source: ValueSource;
}

export interface DimensionAnnotation {
  id: string;
  text: string;
  value_meters?: number | null;
  position: [number, number];
  bbox?: number[] | null;
  floor: number;
}

/** The drawing of an upper floor; IARModel itself describes the ground floor's drawing. */
export interface FloorPlan {
  floor: number;
  scale: ScaleInfo;
  image_size: [number, number];
  /** Position of the drawing's top-left corner in the ground floor's frame, in metres. */
  offset: [number, number];
  offset_source: ValueSource;
}

export interface FloorSource {
  floor: number;
  filename: string;
  source_type: "image" | "pdf" | "dxf" | "dwg";
  page_index: number;
  page_count: number;
  preview_url?: string | null;
  analyzed: boolean;
  error?: string | null;
}

export interface IARModel {
  version: string;
  units: Units;
  wall_height: number;
  scale: ScaleInfo;
  config: ArchitecturalConfig;
  image_size: [number, number];
  bounds_meters: [number, number, number, number];
  rooms: RoomPolygon[];
  walls: WallSegment[];
  doors: DoorElement[];
  windows: WindowElement[];
  staircases: StaircaseElement[];
  columns: ColumnElement[];
  dimensions: DimensionAnnotation[];
  warnings: string[];
  floor_plans: FloorPlan[];
}

export type FurnitureKind =
  | "single_bed"
  | "double_bed"
  | "bed"
  | "wardrobe"
  | "nightstand"
  | "desk"
  | "chair"
  | "sofa"
  | "coffee_table"
  | "tv_unit"
  | "armchair"
  | "bookshelf"
  | "kitchen_counter"
  | "stove"
  | "refrigerator"
  | "dining_table"
  | "dining_chair"
  | "toilet"
  | "washbasin"
  | "shower"
  | "bathtub"
  | "ceiling_light"
  | "ceiling_fan"
  | "plant"
  | "rug";

export interface FurnitureItem {
  id: string;
  room_id: string;
  kind: FurnitureKind;
  position: [number, number, number];
  rotation_y: number;
  dimensions: [number, number, number];
}

export type FloorMaterial = "hardwood" | "tile" | "marble" | "carpet" | "concrete";

/** Finishes of one room. Anything left out follows the whole house. */
export interface RoomFinish {
  floor_material?: FloorMaterial | null;
  floor_color?: string | null;
  wall_color?: string | null;
  ceiling_color?: string | null;
}

export interface ModelCustomization {
  wall_color: string;
  exterior_wall_color: string;
  wall_material: "plaster" | "brick" | "concrete" | "wood_panel";
  floor_material: FloorMaterial;
  floor_color: string;
  ceiling_color: string;
  roof_color: string;
  door_style: "standard" | "modern_flush" | "paneled" | "glass" | "double";
  door_color: string;
  window_style: "casement" | "sliding" | "fixed" | "bay" | "picture";
  window_frame_color: string;
  lighting_preset: "daylight" | "warm_evening" | "studio";
  room_finishes: Record<string, RoomFinish>;
  furniture: FurnitureItem[];
  /** Plan-space origin (m) that furniture positions are relative to. */
  furniture_origin?: [number, number] | null;
  /** Unit rates entered by the user, keyed by quantity item. */
  cost_rates: Record<string, number>;
  currency: string;
  /** Limits of the design checks that differ from the starting values, in m, m² or %. */
  check_limits: Record<string, number>;
  title_block: TitleBlock;
}

/** Details for the title block of the drawing sheets. */
export interface TitleBlock {
  client: string;
  address: string;
  drawn_by: string;
  number: string;
  revision: string;
}

export interface CheckResult {
  /** The limit it was compared with; null for something that is missing, such as stairs. */
  key: string | null;
  group: string;
  label: string;
  unit: string;
  kind: "min" | "max" | null;
  subject: string;
  floor: number;
  room_id: string | null;
  value: number | null;
  ok: boolean;
  note: string;
}

export interface ChecksReport {
  results: CheckResult[];
  limits: { key: string; group: string; label: string; unit: string; kind: "min" | "max"; default: number; value: number }[];
  notes: string[];
}

export interface QuantitiesReport {
  scale_source: ValueSource;
  footprint_area_sqm: number;
  total_floor_area_sqm: number;
  items: { key: string; label: string; unit: string; quantity: number }[];
  /** Only for the items that have a rate; null without any rates. */
  total_cost: number | null;
}

export interface DesignOption {
  id: string;
  name: string;
  created_at: string;
}

/** One design with everything needed to show it next to another. */
export interface DesignModel {
  id: string;
  name: string;
  scene: Scene3DData;
  customization: ModelCustomization;
  units: Units;
  floors: number;
  rooms: { name: string; room_type: RoomType; area_sqm: number; floor: number }[];
  quantities: QuantitiesReport & { currency: string };
}

export interface ShareLink {
  token: string;
  created_at: string;
}

/** What a visitor with a read-only link receives. */
export interface SharedModel {
  name: string;
  updated_at: string;
  scene: Scene3DData;
  customization: ModelCustomization;
  units: Units;
  scale_source: ValueSource;
}

export interface PlanVersion {
  id: string;
  label: string;
  created_at: string;
  walls: number;
  rooms: number;
  openings: number;
}

export interface ProjectMetadata {
  id: string;
  name: string;
  description?: string | null;
  status: ProjectStatus;
  progress: number;
  status_message: string;
  error_message?: string | null;
  source_filename?: string | null;
  source_type?: "image" | "pdf" | "dxf" | "dwg" | null;
  preview_url?: string | null;
  thumbnail_url?: string | null;
  created_at: string;
  updated_at: string;
  room_count: number;
  wall_count: number;
}

export interface ProjectDetail extends ProjectMetadata {
  iar?: IARModel | null;
  customization: ModelCustomization;
  floors: FloorSource[];
}

export interface SceneWallMesh {
  id: string;
  floor: number;
  is_exterior: boolean;
  kind?: "full" | "sill" | "lintel" | "low";
  vertices?: number[];
  indices?: number[];
  position?: [number, number, number];
  size?: [number, number, number];
  rotation_y?: number;
}

export interface DiagnosticStage {
  key: string;
  label: string;
  url: string;
}

export interface DiagnosticReport {
  project_id: string;
  stages: DiagnosticStage[];
  validation: {
    valid: boolean;
    issue_count: number;
    issues: { severity: string; category: string; message: string }[];
    metrics: Record<string, number>;
    logs?: string[];
  } | null;
}

export interface SceneOpeningMesh {
  id: string;
  floor: number;
  position: [number, number, number];
  size: [number, number, number];
  rotation_y: number;
  swing_direction?: string;
  style?: string;
}

export interface SceneFloorMesh {
  id: string;
  room_id: string;
  name?: string;
  room_type?: RoomType;
  area_sqm?: number;
  floor: number;
  y: number;
  vertices_2d: [number, number][];
  indices: number[];
}

export interface SceneStairMesh {
  id: string;
  floor: number;
  bounds: [number, number, number, number];
  y_base: number;
  height: number;
  steps: number;
  direction: "north" | "south" | "east" | "west";
  shape?: StaircaseElement["shape"];
  /** Outline and height of every step, from the bottom up. */
  treads?: { outline: [number, number][]; y: number }[];
  /** Solid steps. Missing in models generated by older versions. */
  vertices?: number[];
  indices?: number[];
}

export interface SceneStorey {
  floor: number;
  /** Level of the storey's floor. */
  base: number;
  wall_height: number;
  ceiling_height: number;
}

export interface ScenePart {
  id: string;
  floor: number;
  vertices: number[];
  indices: number[];
}

export interface Scene3DData {
  center_offset: [number, number];
  num_floors: number;
  wall_height: number;
  floor_thickness: number;
  storeys?: SceneStorey[];
  footprint_area_sqm?: number;
  /** Footprint-shaped meshes (vertices/indices) when available, else box fallback. */
  slab: SceneSolid;
  roof: SceneSolid & {
    type?: "flat" | "gable" | "hip";
    gables?: { vertices: number[]; indices: number[] } | null;
    /** Height of the ridge above the ground floor. */
    peak_y?: number;
    /** Why the roof differs from the requested type, if it does. */
    note?: string;
  };
  /** Slabs between storeys, with openings above stairs. */
  storey_slabs?: ScenePart[];
  /** Roofs over what the storey above leaves uncovered. A terrace has a door onto it instead. */
  lower_roofs?: (ScenePart & { terrace: boolean; gables: { vertices: number[]; indices: number[] } | null })[];
  railings?: (ScenePart & { kind: "balcony" | "terrace" | "stairs" | "stairwell"; segments: [number, number, number, number][] })[];
  columns?: (ScenePart & { position: [number, number]; size: number })[];
  /** Wall surfaces seen from inside each room, for rooms with a colour of their own. */
  wall_faces?: (ScenePart & { room_id: string })[];
  walls: SceneWallMesh[];
  doors: SceneOpeningMesh[];
  windows: SceneOpeningMesh[];
  floors: SceneFloorMesh[];
  ceilings: SceneFloorMesh[];
  staircases: SceneStairMesh[];
}

export interface SceneSolid {
  position: [number, number, number];
  size: [number, number, number];
  vertices?: number[];
  indices?: number[];
}

export interface SamplePlanInfo {
  filename: string;
  format: string;
  size_kb: number;
  floors: number;
}
