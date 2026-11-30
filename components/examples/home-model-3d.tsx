"use client";

// 3D model of an example home, matching its EPC property type. Every type is generated from one house model
// (see house-kit.ts): bungalow, detached, semi-detached (pair), terraced (row of four, this home mid-terrace)
// and flat (three-storey block, this flat's floor highlighted). Colours follow the building's era.
import { Bounds, ContactShadows, OrbitControls, useGLTF } from "@react-three/drei";
import { Canvas } from "@react-three/fiber";
import { Suspense, useMemo } from "react";
import * as THREE from "three";
import { Label3D as Html } from "@/components/myhome/label-3d";
import { buildUnit, extractKit, HOUSE_SCALE, type Kit, partGeometry, PARTS, solarSpots, STOREY, UNIT_W } from "./house-kit";

const MODEL = "/models/house/quaternius-house.glb";

export type HomeModelProps = {
  propertyType: string | null | undefined;
  yearBuilt?: number | string | null;
  roofType?: string | null;      // flats: "dwelling_above" = not the top floor
  glazing?: string | null;       // single / secondary -> timber frames, double / triple -> white uPVC
  solar?: boolean;
  heatPump?: boolean;
};

type Unit = { dx: number; mirror: boolean; party: -1 | 0 | 1 | 2; subject: boolean };
type Layout = { storeys: number; units: Unit[] };

function layout(type: string | null | undefined): Layout {
  const W = UNIT_W;
  switch (type) {
    case "bungalow":
      return { storeys: 1, units: [{ dx: 0, mirror: false, party: 0, subject: true }] };
    case "semi_detached":
      return { storeys: 2, units: [{ dx: -W / 2, mirror: false, party: 1, subject: true }, { dx: W / 2, mirror: true, party: 1, subject: false }] };
    case "terraced":
      return {
        storeys: 2,
        units: [0, 1, 2, 3].map((i) => ({ dx: (i - 1.5) * W, mirror: i % 2 === 1, party: (i === 0 || i === 3 ? 1 : 2) as 1 | 2, subject: i === 2 })),
      };
    case "flat":
      return { storeys: 3, units: [{ dx: -W / 2, mirror: false, party: 1, subject: true }, { dx: W / 2, mirror: true, party: 1, subject: false }] };
    default:
      return { storeys: 2, units: [{ dx: 0, mirror: false, party: 0, subject: true }] };
  }
}

// Typical UK walls and roofs by age band.
function palette(type: string | null | undefined, year: number | null) {
  const y = year ?? 1965;
  if (type === "bungalow") return { wall: "#ece6d8", roof: "#6e4a3a" };            // painted render, brown concrete tile
  if (y < 1919) return { wall: "#9c4f38", roof: "#4a4f58" };                        // Victorian red brick, Welsh slate
  if (y < 1945) return { wall: "#e3d8c0", roof: "#8f4a36" };                        // interwar render, clay tile
  if (y < 1980) return { wall: type === "flat" ? "#b88f63" : "#a9694a", roof: "#5b5651" }; // post-war brick, concrete tile
  return { wall: "#c9a16c", roof: "#6a6762" };                                       // modern buff brick, grey tile
}

function shade(hex: string, f: number): string {
  const c = new THREE.Color(hex);
  const hsl = { h: 0, s: 0, l: 0 };
  c.getHSL(hsl);
  return `#${new THREE.Color().setHSL(hsl.h, hsl.s, Math.min(0.92, Math.max(0.08, hsl.l * f))).getHexString()}`;
}

function UnitMesh({ kit, unit, colors }: { kit: Kit; unit: Unit; colors: Record<string, string> }) {
  const geos = useMemo(
    () => PARTS.map((p) => ({ p, g: partGeometry(kit[p], unit.mirror, unit.dx) })),
    [kit, unit.mirror, unit.dx],
  );
  return (
    <>
      {geos.map(({ p, g }) => (
        <mesh key={p} geometry={g} castShadow receiveShadow>
          <meshStandardMaterial color={colors[p]} roughness={p === "glass" ? 0.15 : p === "roof" ? 0.85 : 0.75}
            metalness={p === "glass" ? 0.35 : 0} />
        </mesh>
      ))}
    </>
  );
}

function SolarPanels({ unit, roofDy }: { unit: Unit; roofDy: number }) {
  const { centres, normal, along } = useMemo(() => solarSpots(roofDy), [roofDy]);
  const m = unit.mirror ? -1 : 1;
  // panel frame: y along the normal, z across the slope, x up the slope
  const basis = new THREE.Matrix4().makeBasis(
    new THREE.Vector3(along.x * m, along.y, 0), new THREE.Vector3(normal.x * m, normal.y, 0), new THREE.Vector3(0, 0, 1));
  const q = new THREE.Quaternion().setFromRotationMatrix(basis);
  return (
    <>
      {centres.map((c, i) => (
        <mesh key={i} position={[c.x * m + unit.dx, c.y, c.z]} quaternion={q} castShadow>
          <boxGeometry args={[0.38, 0.035, 0.32]} />
          <meshStandardMaterial color="#1f2f57" metalness={0.55} roughness={0.25} />
        </mesh>
      ))}
    </>
  );
}

function Street({ props }: { props: HomeModelProps }) {
  const { scene } = useGLTF(MODEL);
  const kit = useMemo(() => extractKit(scene), [scene]);
  const lay = layout(props.propertyType);
  const year = props.yearBuilt != null && !Number.isNaN(Number(props.yearBuilt)) ? Number(props.yearBuilt) : null;
  const pal = palette(props.propertyType, year);
  const timber = props.glazing === "single" || props.glazing === "secondary";

  // one built unit per (storeys, party side); mirrored copies reuse it
  const built = useMemo(() => {
    const m = new Map<string, Kit>();
    for (const u of lay.units) {
      const key = `${lay.storeys}:${u.party}`;
      if (!m.has(key)) {
        let k = buildUnit(kit, lay.storeys, u.party === 2 ? 1 : (u.party as -1 | 0 | 1));
        if (u.party === 2) k = buildUnit(k, 2, -1); // both sides are party walls
        m.set(key, k);
      }
    }
    return m;
  }, [kit, lay.storeys, lay.units]);

  const subject = lay.units.find((u) => u.subject)!;
  const roofTop = (lay.storeys === 1 ? 3.17 - (1.621 - 1.165) : 3.17 + (lay.storeys - 2) * STOREY);
  // flats: highlight this flat's floor (top floor unless there is a dwelling above)
  const topFloor = props.roofType !== "dwelling_above";
  const floor = lay.storeys >= 3 ? (topFloor ? lay.storeys - 1 : 1) : null;
  const floorY = floor == null ? null : floor === 0 ? [0.13, 0.99] : [0.99 + (floor - 1) * STOREY, 0.99 + floor * STOREY];
  const tag = props.propertyType === "flat" ? `This flat (${topFloor ? "top floor" : "a dwelling above"})` : "This home";

  return (
    <>
      <mesh rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
        <planeGeometry args={[120, 90]} />
        <meshStandardMaterial color="#8fae74" />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.01, 7.6]} receiveShadow>
        <planeGeometry args={[120, 3]} />
        <meshStandardMaterial color="#cfc8ba" />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.015, 11.6]} receiveShadow>
        <planeGeometry args={[120, 5]} />
        <meshStandardMaterial color="#4b4f55" />
      </mesh>
      <Bounds fit clip observe margin={props.propertyType === "terraced" ? 1.0 : 1.12}>
        <group scale={HOUSE_SCALE}>
          {lay.units.map((u, i) => {
            const k = built.get(`${lay.storeys}:${u.party}`)!;
            const wall = u.subject ? pal.wall : shade(pal.wall, i % 2 ? 1.08 : 0.93);
            const colors = {
              siding: wall, roof: pal.roof, trim: timber && u.subject ? "#5a3d26" : "#f2f1ec",
              base: "#9a958b", glass: "#2c3742", wood: u.subject ? "#264d3b" : "#6b3b2a",
            };
            return <UnitMesh key={i} kit={k} unit={u} colors={colors} />;
          })}
          {props.solar && <SolarPanels unit={subject} roofDy={lay.storeys === 1 ? -(1.621 - 1.165) : (lay.storeys - 2) * STOREY} />}
          {props.heatPump && (
            <group position={[subject.dx + (subject.mirror ? 1 : -1) * 1.35, 0.2, 0.2]}>
              <mesh castShadow>
                <boxGeometry args={[0.42, 0.36, 0.2]} />
                <meshStandardMaterial color="#e8ecef" />
              </mesh>
              <mesh position={[0, 0.01, 0.105]}>
                <circleGeometry args={[0.12, 24]} />
                <meshStandardMaterial color="#5b6670" />
              </mesh>
            </group>
          )}
          {floorY && (
            <mesh position={[subject.dx, (floorY[0] + floorY[1]) / 2, 1.37]}>
              <planeGeometry args={[2.2, floorY[1] - floorY[0]]} />
              <meshStandardMaterial color="#2fd17a" emissive="#2fd17a" emissiveIntensity={0.6} transparent opacity={0.22} depthWrite={false} />
            </mesh>
          )}
          {lay.units.length > 1 && (
            <Html position={[subject.dx, floorY ? floorY[1] + 0.1 : roofTop + 0.35, floorY ? 1.6 : 0]} center zIndexRange={[20, 0]}>
              <div className="h3d-label done">{tag}</div>
            </Html>
          )}
        </group>
      </Bounds>
    </>
  );
}

// wide rows are seen more from the front so they fill the frame; single homes from the front-left corner
const CAMERA: Record<string, THREE.Vector3Tuple> = { terraced: [-5, 7, 18], semi_detached: [-8, 6.5, 16], flat: [-8, 6, 16] };

export default function HomeModel3D(props: HomeModelProps) {
  return (
    <Canvas shadows camera={{ position: CAMERA[props.propertyType ?? ""] ?? [-9, 6.5, 15], fov: 38 }} dpr={[1, 2]}>
      <color attach="background" args={["#dfe8ef"]} />
      <hemisphereLight args={["#e4ecf5", "#6b6458", 1.15]} />
      <directionalLight position={[-14, 24, 18]} intensity={2.1} castShadow shadow-mapSize={[2048, 2048]}
        shadow-camera-left={-22} shadow-camera-right={22} shadow-camera-top={22} shadow-camera-bottom={-22} />
      <Suspense fallback={<Html center><div className="twin-loading">Building the home…</div></Html>}>
        <Street props={props} />
      </Suspense>
      <ContactShadows position={[0, 0.02, 0]} opacity={0.3} scale={50} blur={2.4} far={16} />
      <OrbitControls makeDefault enablePan={false} minDistance={6} maxDistance={60} maxPolarAngle={Math.PI / 2.1} />
    </Canvas>
  );
}

useGLTF.preload(MODEL);
