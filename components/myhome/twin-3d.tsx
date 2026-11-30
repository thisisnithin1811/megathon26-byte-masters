"use client";

// Digital twin of the customer's home, built on the London Street Starter models in /public
// (licensed pack: see public/models/london/LICENCE.txt). The Victorian terrace house is used for
// houses, the shopfront building (a flat above a shop) for flats. Upgrades are shown on the real model:
// insulated walls are tinted, upgraded glass glows, the slate roof turns see-through over a loft
// insulation layer, solar panels sit on the front roof slope, a heat pump stands in the front garden and
// a smart-thermostat marker sits by the front door.
import { ContactShadows, OrbitControls, useGLTF } from "@react-three/drei";
import { Canvas } from "@react-three/fiber";
import { Suspense, useMemo } from "react";
import * as THREE from "three";
import type { HomeFeatures } from "@/lib/types";
import { Label3D as Html } from "./label-3d"; // drei's <Html> unmounts its root mid-render under React 19

// Medium-detail models copied from public/london-street-starter to a short path: the pack's nested folders
// exceed Windows' 260-character path limit, where Next.js serves those files empty.
const MODELS = {
  house: "/models/london/terrace-house.glb",
  flat: "/models/london/shop-flat.glb",
};
const GLOW = new THREE.Color("#2fd17a");
const PROPOSED = new THREE.Color("#ffb347");

export type TwinView = "split" | "today" | "upgraded";
type Mark = "done" | "proposed";

function has(f: HomeFeatures, id: string): boolean {
  switch (id) {
    case "loft_insulation": return (f.loft_mm ?? 0) >= 200;
    case "cavity_wall_insulation": return f.wall_type === "cavity_filled";
    case "solid_wall_insulation": return f.wall_type === "solid_insulated";
    case "double_glazing": return f.glazing_type === "double" || f.glazing_type === "triple";
    case "smart_thermostat": return f.smart_controls === "smart_thermostat" || f.smart_controls === "smart_zoned";
    case "heat_pump": return f.heating_system === "heat_pump";
    case "solar_pv": return (f.solar_pv_kwp ?? 0) > 0;
    default: return false;
  }
}

const LABEL: Record<string, string> = {
  loft_insulation: "Loft insulation", cavity_wall_insulation: "Cavity wall insulation",
  solid_wall_insulation: "Solid wall insulation", double_glazing: "Double glazing",
  smart_thermostat: "Smart controls", heat_pump: "Heat pump", solar_pv: "Solar panels",
};

function Tag({ position, text, mark }: { position: THREE.Vector3Tuple; text: string; mark: Mark }) {
  return (
    <Html position={position} center distanceFactor={16} zIndexRange={[20, 0]}>
      <div className={`h3d-label ${mark}`}>{mark === "done" ? "✓ " : "+ "}{text}</div>
    </Html>
  );
}

function House({ features, marks, ghost = false, x = 0, title }: {
  features: HomeFeatures; marks: Record<string, Mark>; ghost?: boolean; x?: number;
  title?: { text: string; sub: string; tone: "today" | "upgraded" };
}) {
  const isFlat = features.property_type === "flat";
  const { scene } = useGLTF(isFlat ? MODELS.flat : MODELS.house);
  const walls = marks.cavity_wall_insulation ?? marks.solid_wall_insulation;
  const glazing = marks.double_glazing;
  const loft = marks.loft_insulation;

  const built = useMemo(() => {
    const root = scene.clone(true);
    root.traverse((o) => {
      const mesh = o as THREE.Mesh;
      if (!mesh.isMesh) return;
      mesh.castShadow = !ghost;
      mesh.receiveShadow = true;
      const mats = (Array.isArray(mesh.material) ? mesh.material : [mesh.material]).map((m) => {
        const c = (m as THREE.MeshStandardMaterial).clone();
        const name = c.name || "";
        if (ghost) {
          c.transparent = true;
          c.opacity = 0.28;
          c.depthWrite = false;
        } else if (walls && name.includes("london-stock")) {
          c.emissive = walls === "done" ? GLOW : PROPOSED;
          c.emissiveIntensity = 0.22;
        } else if (glazing && name.includes("glass")) {
          c.emissive = glazing === "done" ? GLOW : PROPOSED;
          c.emissiveIntensity = 0.75;
        } else if (loft && name.includes("slate")) {
          c.transparent = true;
          c.opacity = 0.35;
          c.depthWrite = false;
        }
        return c;
      });
      mesh.material = Array.isArray(mesh.material) ? mats : mats[0];
    });
    // fronts on z = 0, centred on x = 0, standing on y = 0 (same convention as the pack's example)
    root.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(root);
    root.position.set(-(box.min.x + box.max.x) / 2, -box.min.y, -box.max.z);
    root.updateMatrixWorld(true);
    const house = new THREE.Box3().setFromObject(root);
    // main roof only: slate parts that reach near the ridge (the rear extension's low roof is also slate)
    const slates: THREE.Box3[] = [];
    root.traverse((o) => {
      const mesh = o as THREE.Mesh;
      if (!mesh.isMesh) return;
      const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
      if (mats.some((m) => (m.name || "").includes("slate"))) slates.push(new THREE.Box3().setFromObject(mesh));
    });
    const ridge = slates.reduce((y, b) => Math.max(y, b.max.y), -Infinity);
    const roof = new THREE.Box3();
    slates.filter((b) => b.max.y >= ridge - 1.0).forEach((b) => roof.union(b));
    const door = new THREE.Vector3();
    const doorObj = root.getObjectByName("london-door") ?? root.getObjectByName("shop-door");
    if (doorObj) doorObj.getWorldPosition(door);
    else door.set(0, 1.2, house.max.z);
    return { root, house, roof: roof.isEmpty() ? null : roof, door };
  }, [scene, ghost, walls, glazing, loft]);

  const { root, house, roof, door } = built;
  const w = house.max.x - house.min.x;
  const yardFront = house.max.z;
  const roofTop = roof ? roof.max.y : house.max.y;
  // eaves: the roof's lowest point can include a bay-window roof, so estimate the eaves from the ridge
  const roofLow = roof ? Math.max(roof.min.y, roof.max.y - 2.4) : house.max.y - 2;
  const roofFront = roof ? roof.max.z : yardFront;
  const roofBack = roof ? roof.min.z : house.min.z;
  const slopeDepth = Math.max(0.5, (roofFront - roofBack) / 2);
  const slopeAngle = Math.atan2(roofTop - roofLow, slopeDepth);
  const front = roof ? Math.min(roof.max.z, yardFront) : yardFront; // the house's front wall
  const hp = !ghost && (marks.heat_pump || has(features, "heat_pump"));
  const solar = !ghost && (marks.solar_pv || has(features, "solar_pv"));
  const smart = !ghost && (marks.smart_thermostat || has(features, "smart_thermostat"));

  return (
    <group position={[x, 0, 0]}>
      <primitive object={root} />
      {!ghost && loft && roof && (
        <mesh position={[0, roofLow + 0.12, (roofFront + roofBack) / 2]}>
          <boxGeometry args={[w * 0.92, 0.22, (roofFront - roofBack) * 0.9]} />
          <meshStandardMaterial color="#f2c94c" emissive={loft === "done" ? "#f2c94c" : "#ffb347"} emissiveIntensity={0.45} />
        </mesh>
      )}
      {solar && (
        <group position={[0, (roofTop + roofLow) / 2 + 0.12, roofFront - slopeDepth / 2]} rotation={[slopeAngle, 0, 0]}>
          {[-1, 0, 1].map((col) =>
            [-0.5, 0.5].map((row) => (
              <mesh key={`${col}${row}`} position={[col * (w * 0.26), 0, row * slopeDepth * 0.42]} castShadow>
                <boxGeometry args={[w * 0.24, 0.05, slopeDepth * 0.38]} />
                <meshStandardMaterial color="#1c2d5a" metalness={0.6} roughness={0.25}
                  emissive={marks.solar_pv === "proposed" ? PROPOSED : "#000"} emissiveIntensity={marks.solar_pv === "proposed" ? 0.25 : 0} />
              </mesh>
            )),
          )}
        </group>
      )}
      {hp && (
        <group position={[house.min.x + 0.7, 0.45, front + Math.min(0.9, Math.max(0.5, (yardFront - front) / 2))]}>
          <mesh castShadow>
            <boxGeometry args={[1.0, 0.9, 0.45]} />
            <meshStandardMaterial color="#e8ecef" emissive={marks.heat_pump === "proposed" ? PROPOSED : marks.heat_pump ? GLOW : "#000"} emissiveIntensity={marks.heat_pump ? 0.35 : 0} />
          </mesh>
          <mesh position={[0, 0.05, 0.24]}>
            <circleGeometry args={[0.3, 24]} />
            <meshStandardMaterial color="#5b6670" />
          </mesh>
        </group>
      )}
      {smart && (
        <mesh position={[door.x + 0.75, Math.max(1.3, door.y), front + 0.08]}>
          <circleGeometry args={[0.15, 24]} />
          <meshStandardMaterial color="#ffffff" emissive={marks.smart_thermostat === "proposed" ? PROPOSED : GLOW} emissiveIntensity={0.9} />
        </mesh>
      )}

      {!ghost && title && (
        <Html position={[0, roofTop + 1.4, 0]} center distanceFactor={18} zIndexRange={[30, 0]}>
          <div className={`twin-title ${title.tone}`}><b>{title.text}</b><span>{title.sub}</span></div>
        </Html>
      )}
      {!ghost && Object.entries(marks).map(([id, mark]) => {
        const pos: Record<string, THREE.Vector3Tuple> = {
          loft_insulation: [-w / 2 + 0.6, roofLow + 0.9, front],
          cavity_wall_insulation: [-w / 2 - 0.3, house.max.y * 0.35, front],
          solid_wall_insulation: [-w / 2 - 0.3, house.max.y * 0.35, front],
          double_glazing: [w / 2 - 0.4, house.max.y * 0.55, front + 0.3],
          smart_thermostat: [door.x + 0.75, Math.max(1.3, door.y) + 0.6, front + 0.2],
          heat_pump: [house.min.x + 0.7, 1.5, front + 0.7],
          solar_pv: [0, roofTop + 0.4, roofFront - slopeDepth / 2],
        };
        return pos[id] ? <Tag key={id} position={pos[id]} text={LABEL[id] ?? id} mark={mark} /> : null;
      })}
    </group>
  );
}

function Street({ today, upgraded, view }: {
  today: { features: HomeFeatures; marks: Record<string, Mark>; title: { text: string; sub: string; tone: "today" } };
  upgraded: { features: HomeFeatures; marks: Record<string, Mark>; title: { text: string; sub: string; tone: "upgraded" } };
  view: TwinView;
}) {
  const width = 5.3;
  const gap = view === "split" ? width + 3 : 0; // Today and Upgraded only: no neighbouring houses are drawn
  return (
    <>
      <mesh rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
        <planeGeometry args={[80, 60]} />
        <meshStandardMaterial color="#8fae74" />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.01, 4.2]} receiveShadow>
        <planeGeometry args={[80, 3.2]} />
        <meshStandardMaterial color="#cfc8ba" />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.015, 8]} receiveShadow>
        <planeGeometry args={[80, 4.5]} />
        <meshStandardMaterial color="#4b4f55" />
      </mesh>
      {view !== "upgraded" && <House {...today} x={-gap / 2} />}
      {view !== "today" && <House {...upgraded} x={gap / 2} />}
    </>
  );
}

export default function Twin3D(props: {
  today: { features: HomeFeatures; marks: Record<string, Mark>; title: { text: string; sub: string; tone: "today" } };
  upgraded: { features: HomeFeatures; marks: Record<string, Mark>; title: { text: string; sub: string; tone: "upgraded" } };
  view: TwinView;
}) {
  const far = props.view === "split";
  return (
    <Canvas shadows camera={{ position: far ? [6, 9, 26] : [9, 7, 17], fov: 40 }} dpr={[1, 2]}>
      <color attach="background" args={["#dfe8ef"]} />
      <hemisphereLight args={["#dfe8f2", "#6b6458", 1.2]} />
      <directionalLight position={[-12, 22, 18]} intensity={2.0} castShadow shadow-mapSize={[2048, 2048]}
        shadow-camera-left={-20} shadow-camera-right={20} shadow-camera-top={20} shadow-camera-bottom={-20} />
      <Suspense fallback={<Html center><div className="twin-loading">Loading your street…</div></Html>}>
        <Street {...props} />
      </Suspense>
      <ContactShadows position={[0, 0.02, 0]} opacity={0.3} scale={40} blur={2.4} far={14} />
      <OrbitControls target={[0, 3.5, -3]} enablePan={false} minDistance={8} maxDistance={45} maxPolarAngle={Math.PI / 2.1} />
    </Canvas>
  );
}

useGLTF.preload(MODELS.house);
