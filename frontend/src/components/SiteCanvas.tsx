import { useState } from 'react';
import { ZoomIn, ZoomOut, RotateCcw } from 'lucide-react';
import type { SiteGeometry } from '../types';

interface Props {
  siteGeometry: SiteGeometry;
  baselineDrivewayBbox?: number[];
  candidateDriveway?: { center_x_m: number; width_m: number; label: string; feasible: boolean };
  undeclaredDriveway?: boolean;
  draggable?: boolean;
  onDrivewayCenterChange?: (x: number) => void;
  onSelectElement?: (id: string) => void;
}

const SCALE = 12; // SVG units per metre
const PAD_X = 48;

function extractPlotExtent(siteGeometry: SiteGeometry) {
  const pb = siteGeometry.plot_boundary;
  const bb = pb?.bbox;
  if (bb && bb.length === 4 && bb[2] > bb[0] && bb[3] > bb[1]) {
    return { minX: bb[0], maxX: bb[2], minY: bb[1] - 10, maxY: bb[3] + 3 };
  }
  const ring = (pb as { coordinates?: number[][][] } | undefined)?.coordinates?.[0];
  if (ring && ring.length >= 3) {
    const xs = ring.map(p => p[0]);
    const ys = ring.map(p => p[1]);
    return { minX: Math.min(...xs), maxX: Math.max(...xs), minY: Math.min(...ys) - 10, maxY: Math.max(...ys) + 3 };
  }
  return { minX: 0, maxX: 60, minY: -10, maxY: 48 };
}

function makeCoordHelpers(ext: { minX: number; maxX: number; minY: number; maxY: number }) {
  const toSvgX = (mx: number) => PAD_X + (mx - ext.minX) * SCALE;
  const toSvgY = (my: number) => 24 + (ext.maxY - my) * SCALE;
  const bboxRect = (bbox: number[]) => {
    const [x1, y1, x2, y2] = bbox;
    return { x: toSvgX(x1), y: toSvgY(y2), width: (x2 - x1) * SCALE, height: (y2 - y1) * SCALE };
  };
  const ringPoints = (geom: { coordinates?: number[][][] } | undefined): string | null => {
    const ring = geom?.coordinates?.[0];
    if (!ring || ring.length < 3) return null;
    return ring.map(p => `${toSvgX(p[0]).toFixed(1)},${toSvgY(p[1]).toFixed(1)}`).join(' ');
  };
  return {
    toSvgX,
    toSvgY,
    bboxRect,
    ringPoints,
    svgW: PAD_X * 2 + Math.max(ext.maxX - ext.minX, 20) * SCALE,
    svgH: 48 + Math.max(ext.maxY - ext.minY, 20) * SCALE,
  };
}

export function SiteCanvas({
  siteGeometry,
  baselineDrivewayBbox,
  candidateDriveway,
  undeclaredDriveway = false,
  draggable = false,
  onDrivewayCenterChange,
  onSelectElement,
}: Props) {
  const [zoom, setZoom] = useState(1);
  const [layers, setLayers] = useState({
    pavement: true,
    accessibility: true,
    crossing: true,
    water: true,
    electrical: true,
    emergency: true,
    baselineGhost: true,
  });
  const [dragging, setDragging] = useState(false);

  const toggle = (k: keyof typeof layers) => setLayers(prev => ({ ...prev, [k]: !prev[k] }));
  const ext = extractPlotExtent(siteGeometry);
  const { toSvgX, toSvgY, bboxRect, ringPoints, svgW, svgH } = makeCoordHelpers(ext);

  const dvBbox = siteGeometry.driveway?.bbox || [6, -2, 12, 14];
  const dvRect = bboxRect(dvBbox);
  const dvPoly = ringPoints(siteGeometry.driveway as { coordinates?: number[][][] } | undefined);
  const plotPoly = ringPoints(siteGeometry.plot_boundary as { coordinates?: number[][][] } | undefined);
  const roadRect = bboxRect(siteGeometry.public_road_frontage?.bbox || [ext.minX, ext.minY, ext.maxX, ext.minY + 10]);
  const plotRect = bboxRect(siteGeometry.plot_boundary?.bbox || [ext.minX, ext.minY + 10, ext.maxX, ext.maxY - 3]);
  const bldgRect = bboxRect(siteGeometry.building_footprint?.bbox || [12, 10, 48, 38]);
  const pavRect = bboxRect(siteGeometry.public_pavement?.bbox || [ext.minX, ext.minY + 10, ext.maxX, ext.minY + 13.5]);
  const branchRect = bboxRect(siteGeometry.accessible_route_branch?.bbox || [24.9, 1.75, 27.1, 10]);
  const crossRect = bboxRect(siteGeometry.pedestrian_crossing?.bbox || [28, -10, 33, 0]);
  const waterRect = bboxRect(siteGeometry.water_corridor?.bbox || [34, -8, 39, 12]);
  const elecRect = bboxRect(siteGeometry.electrical_corridor?.bbox || [46, -8, 50, 12]);
  const emgRect = bboxRect(siteGeometry.emergency_corridor?.bbox || [51, 0, 58, 42]);

  const handlePointerMove = (e: React.PointerEvent<SVGSVGElement>) => {
    if (!dragging || !onDrivewayCenterChange) return;
    const svg = e.currentTarget;
    const pt = svg.createSVGPoint();
    pt.x = e.clientX;
    pt.y = e.clientY;
    const ctm = svg.getScreenCTM();
    if (!ctm) return;
    const local = pt.matrixTransform(ctm.inverse());
    const metresX = ext.minX + (local.x - PAD_X) / SCALE;
    onDrivewayCenterChange(Math.max(ext.minX + 4, Math.min(ext.maxX - 4, Math.round(metresX * 2) / 2)));
  };

  const candRect = candidateDriveway
    ? bboxRect([
        candidateDriveway.center_x_m - candidateDriveway.width_m / 2,
        -2,
        candidateDriveway.center_x_m + candidateDriveway.width_m / 2,
        14,
      ])
    : null;

  return (
    <div className="pl-canvas-box">
      <div className="pl-canvas-toolbar">
        <button className={`pl-layer-chip ${layers.pavement ? 'on' : ''}`} onClick={() => toggle('pavement')}>
          <span className="pl-swatch" style={{ background: '#8fb3a5' }} /> Pavement
        </button>
        <button className={`pl-layer-chip ${layers.accessibility ? 'on' : ''}`} onClick={() => toggle('accessibility')}>
          <span className="pl-swatch" style={{ background: '#0d6e5b' }} /> Accessible route
        </button>
        <button className={`pl-layer-chip ${layers.crossing ? 'on' : ''}`} onClick={() => toggle('crossing')}>
          <span className="pl-swatch" style={{ background: '#334155' }} /> Crossing
        </button>
        <button className={`pl-layer-chip ${layers.water ? 'on' : ''}`} onClick={() => toggle('water')}>
          <span className="pl-swatch" style={{ background: '#2563eb' }} /> Water DN300
        </button>
        <button className={`pl-layer-chip ${layers.electrical ? 'on' : ''}`} onClick={() => toggle('electrical')}>
          <span className="pl-swatch" style={{ background: '#d97706' }} /> 11kV Elec
        </button>
        <button className={`pl-layer-chip ${layers.emergency ? 'on' : ''}`} onClick={() => toggle('emergency')}>
          <span className="pl-swatch" style={{ background: '#c23333' }} /> Emergency
        </button>
        {baselineDrivewayBbox && (
          <button className={`pl-layer-chip ${layers.baselineGhost ? 'on' : ''}`} onClick={() => toggle('baselineGhost')}>
            <span className="pl-swatch" style={{ background: '#c23333', opacity: 0.45 }} /> Removed Rev 06
          </button>
        )}
        <div style={{ marginLeft: 'auto', display: 'flex', gap: 4 }}>
          <button className="pl-btn sm" aria-label="Zoom out" onClick={() => setZoom(z => Math.max(0.75, +(z - 0.15).toFixed(2)))}><ZoomOut size={13} /></button>
          <button className="pl-btn sm" aria-label="Reset zoom" onClick={() => setZoom(1)}><RotateCcw size={13} /></button>
          <button className="pl-btn sm" aria-label="Zoom in" onClick={() => setZoom(z => Math.min(1.6, +(z + 0.15).toFixed(2)))}><ZoomIn size={13} /></button>
        </div>
      </div>

      <div style={{ overflow: 'auto', maxHeight: 540, background: '#fafcfb', padding: 8 }}>
        <svg
          viewBox={`0 0 ${svgW} ${svgH}`}
          style={{ width: `${zoom * 100}%`, minWidth: 680, display: 'block', userSelect: 'none' }}
          onPointerMove={handlePointerMove}
          onPointerUp={() => setDragging(false)}
          onPointerLeave={() => setDragging(false)}
        >
          <defs>
            <pattern id="hatchRed" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <line x1="0" y1="0" x2="0" y2="8" stroke="#c23333" strokeWidth="1.4" strokeOpacity="0.45" />
            </pattern>
            <pattern id="hatchBlue" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(-45)">
              <line x1="0" y1="0" x2="0" y2="8" stroke="#2563eb" strokeWidth="1.2" strokeOpacity="0.35" />
            </pattern>
            <pattern id="hatchPurple" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <line x1="0" y1="0" x2="0" y2="7" stroke="#6b38b3" strokeWidth="1.5" strokeOpacity="0.4" />
            </pattern>
          </defs>

          {/* Background grid lines every 10m */}
          {Array.from({ length: 7 }, (_, i) => i * 10).map(mx => (
            <g key={`gx-${mx}`}>
              <line x1={toSvgX(mx)} y1={toSvgY(45)} x2={toSvgX(mx)} y2={toSvgY(-10)} stroke="#e6eceb" strokeWidth="1" />
              <text x={toSvgX(mx)} y={toSvgY(-10) + 14} textAnchor="middle" fontSize="9.5" fill="#6d7e85">{mx}m</text>
            </g>
          ))}

          {/* Public road frontage */}
          <rect {...roadRect} fill="#e5eaec" stroke="#98a8ae" strokeWidth="1" />
          <text x={toSvgX(3)} y={toSvgY(-5.5)} fontSize="10" fill="#4f6068" fontWeight="600">PUBLIC ROAD FRONTAGE (SYNTHETIC)</text>

          {/* Pedestrian crossing */}
          {layers.crossing && (
            <g style={{ cursor: 'pointer' }} onClick={() => onSelectElement?.('EL-CROSSING')}>
              <rect {...crossRect} fill="#f8fafc" stroke="#334155" strokeWidth="1.2" />
              {[0.5, 1.4, 2.3, 3.2, 4.1].map((off, idx) => (
                <rect key={idx} x={toSvgX((siteGeometry.pedestrian_crossing.bbox?.[0] ?? 28) + off)} y={toSvgY(-0.8)} width={0.5 * SCALE} height={8.4 * SCALE} fill="#334155" />
              ))}
              <text x={toSvgX(30.5)} y={toSvgY(-10.8) + 14} textAnchor="middle" fontSize="8.5" fill="#1e293b" fontWeight="700">CROSSING</text>
            </g>
          )}

          {/* Pavement */}
          {layers.pavement && (
            <rect {...pavRect} fill="#e8f1ee" stroke="#8fb3a5" strokeWidth="1" />
          )}

          {/* Water corridor */}
          {layers.water && (
            <g style={{ cursor: 'pointer' }} onClick={() => onSelectElement?.('EL-WATER')}>
              <rect {...waterRect} fill="url(#hatchBlue)" stroke="#2563eb" strokeWidth="1.5" strokeDasharray="5,3" />
              <text x={waterRect.x + waterRect.width / 2} y={waterRect.y + 16} textAnchor="middle" fontSize="8.5" fill="#1d4ed8" fontWeight="700">WATER</text>
              <text x={waterRect.x + waterRect.width / 2} y={waterRect.y + 27} textAnchor="middle" fontSize="8" fill="#1d4ed8">DN300</text>
            </g>
          )}

          {/* Electrical corridor */}
          {layers.electrical && (
            <g style={{ cursor: 'pointer' }} onClick={() => onSelectElement?.('EL-ELEC')}>
              <rect {...elecRect} fill="#fef3c7" fillOpacity="0.72" stroke="#d97706" strokeWidth="1.5" strokeDasharray="5,3" />
              <text x={elecRect.x + elecRect.width / 2} y={elecRect.y + 16} textAnchor="middle" fontSize="8.5" fill="#b45309" fontWeight="700">11kV</text>
              <text x={elecRect.x + elecRect.width / 2} y={elecRect.y + 27} textAnchor="middle" fontSize="8" fill="#b45309">ELEC</text>
            </g>
          )}

          {/* Emergency corridor */}
          {layers.emergency && (
            <g style={{ cursor: 'pointer' }} onClick={() => onSelectElement?.('EL-EMERGENCY')}>
              <rect {...emgRect} fill="url(#hatchRed)" stroke="#c23333" strokeWidth="1.5" />
              <text x={emgRect.x + emgRect.width / 2} y={emgRect.y + emgRect.height / 2} textAnchor="middle" fontSize="9.5" fill="#991b1b" fontWeight="700" transform={`rotate(-90 ${emgRect.x + emgRect.width / 2} ${emgRect.y + emgRect.height / 2})`}>EMERGENCY CORRIDOR (7.0m)</text>
            </g>
          )}

          {/* Plot boundary */}
          {plotPoly ? (
            <polygon points={plotPoly} fill="none" stroke="#132229" strokeWidth="2.2" />
          ) : (
            <rect {...plotRect} fill="none" stroke="#132229" strokeWidth="2.2" />
          )}
          <text x={plotRect.x + 8} y={plotRect.y + 16} fontSize="10" fill="#132229" fontWeight="700">
            PLOT BOUNDARY · {(ext.maxX - ext.minX).toFixed(0)} m × {(ext.maxY - ext.minY - 13).toFixed(0)} m (SYNTHETIC)
          </text>

          {/* Building footprint */}
          <g style={{ cursor: 'pointer' }} onClick={() => onSelectElement?.('EL-BUILDING')}>
            <rect {...bldgRect} fill="#e6edf0" stroke="#1f3a47" strokeWidth="1.6" />
            <text x={bldgRect.x + bldgRect.width / 2} y={bldgRect.y + bldgRect.height / 2 - 6} textAnchor="middle" fontSize="14" fill="#132229" fontWeight="700">PROPOSED BUILDING · G+12</text>
            <text x={bldgRect.x + bldgRect.width / 2} y={bldgRect.y + bldgRect.height / 2 + 13} textAnchor="middle" fontSize="10.5" fill="#4f646e">2 Basement Levels · 120 Parking Spaces</text>
          </g>

          {/* Accessible route */}
          {layers.accessibility && (
            <g style={{ cursor: 'pointer' }} onClick={() => onSelectElement?.('EL-ACC-BRANCH')}>
              <line x1={toSvgX(0)} y1={toSvgY(1.75)} x2={toSvgX(60)} y2={toSvgY(1.75)} stroke="#0d6e5b" strokeWidth="4" />
              <rect {...branchRect} fill="#b8e6da" fillOpacity="0.85" stroke="#0d6e5b" strokeWidth="1.6" />
              <circle cx={toSvgX(26)} cy={toSvgY(10)} r="5.5" fill="#0d6e5b" />
              <text x={toSvgX(26)} y={toSvgY(11.3)} textAnchor="middle" fontSize="8.5" fill="#0d6e5b" fontWeight="700">PED. ENTRANCE</text>
            </g>
          )}

          {/* Baseline removed ghost */}
          {baselineDrivewayBbox && layers.baselineGhost && Math.abs(baselineDrivewayBbox[0] - dvBbox[0]) > 0.2 && (
            <g>
              <rect {...bboxRect(baselineDrivewayBbox)} fill="rgba(194,51,51,0.10)" stroke="#c23333" strokeWidth="1.8" strokeDasharray="6,4" />
              <text x={bboxRect(baselineDrivewayBbox).x + bboxRect(baselineDrivewayBbox).width / 2} y={bboxRect(baselineDrivewayBbox).y + 20} textAnchor="middle" fontSize="8.5" fill="#c23333" fontWeight="700">REMOVED</text>
              <text x={bboxRect(baselineDrivewayBbox).x + bboxRect(baselineDrivewayBbox).width / 2} y={bboxRect(baselineDrivewayBbox).y + 32} textAnchor="middle" fontSize="8" fill="#c23333">REV-06</text>
            </g>
          )}

          {/* Active Driveway */}
          <g
            style={{ cursor: draggable ? 'ew-resize' : 'pointer' }}
            onPointerDown={() => { if (draggable) setDragging(true); }}
            onClick={() => onSelectElement?.('EL-DRIVEWAY')}
          >
            {dvPoly ? (
              <polygon
                points={dvPoly}
                fill={undeclaredDriveway ? 'url(#hatchPurple)' : 'rgba(13,110,91,0.22)'}
                stroke={undeclaredDriveway ? '#6b38b3' : '#0d6e5b'}
                strokeWidth="2.4"
              />
            ) : (
              <rect
                {...dvRect}
                fill={undeclaredDriveway ? 'url(#hatchPurple)' : 'rgba(13,110,91,0.22)'}
                stroke={undeclaredDriveway ? '#6b38b3' : '#0d6e5b'}
                strokeWidth="2.4"
              />
            )}
            <text x={dvRect.x + dvRect.width / 2} y={dvRect.y + dvRect.height / 2 - 4} textAnchor="middle" fontSize="9.5" fill={undeclaredDriveway ? '#4c1d95' : '#0a4d3f'} fontWeight="800">
              {undeclaredDriveway ? 'UNDECLARED' : 'DRIVEWAY'}
            </text>
            <text x={dvRect.x + dvRect.width / 2} y={dvRect.y + dvRect.height / 2 + 9} textAnchor="middle" fontSize="8.5" fill={undeclaredDriveway ? '#4c1d95' : '#0a4d3f'} fontWeight="700">
              x={(siteGeometry.driveway.center_x_m ?? 9).toFixed(1)}m
            </text>
          </g>

          {/* Optional Candidate Overlay */}
          {candRect && candidateDriveway && (
            <g>
              <rect
                {...candRect}
                fill={candidateDriveway.feasible ? 'rgba(20,122,82,0.22)' : 'rgba(194,51,51,0.18)'}
                stroke={candidateDriveway.feasible ? '#147a52' : '#c23333'}
                strokeWidth="2.6"
                strokeDasharray="6,3"
              />
              <text x={candRect.x + candRect.width / 2} y={candRect.y - 6} textAnchor="middle" fontSize="9.5" fill={candidateDriveway.feasible ? '#147a52' : '#c23333'} fontWeight="800">
                {candidateDriveway.label}
              </text>
            </g>
          )}
        </svg>
      </div>
    </div>
  );
}
