"use client";

// HTML label pinned to a point in a react-three-fiber scene: a drop-in for the subset of drei's <Html> we use
// (position, center, distanceFactor, zIndexRange). drei 10's <Html> unmounts its private React root
// synchronously in a layout-effect cleanup, which React 19 reports as "Attempted to synchronously unmount a
// root while React was already rendering" whenever a label disappears (view switch, upgrade toggled). This
// version removes the element at once but defers the root's unmount until React has finished.
import { useFrame, useThree } from "@react-three/fiber";
import { type ReactNode, useLayoutEffect, useMemo, useRef } from "react";
import { createRoot, type Root } from "react-dom/client";
import * as THREE from "three";

const v = new THREE.Vector3();
const cam = new THREE.Vector3();

export function Label3D({ position = [0, 0, 0], center = false, distanceFactor, zIndexRange = [16777271, 0], children }: {
  position?: THREE.Vector3Tuple;
  center?: boolean;
  distanceFactor?: number;
  zIndexRange?: [number, number];
  children: ReactNode;
}) {
  const group = useRef<THREE.Group>(null);
  const root = useRef<Root | null>(null);
  const node = useRef<HTMLDivElement | null>(null);
  const { gl, camera, size, events } = useThree();
  const target = (events.connected as HTMLElement | undefined) ?? (gl.domElement.parentNode as HTMLElement | null);
  const inner = useMemo(
    () => <div style={center ? { transform: "translate3d(-50%,-50%,0)" } : undefined}>{children}</div>,
    [center, children],
  );
  const latest = useRef(inner);
  latest.current = inner;

  useLayoutEffect(() => {
    // a fresh element per mount: the previous root may still be waiting for its deferred unmount
    const el = document.createElement("div");
    el.style.cssText = "position:absolute;top:0;left:0;pointer-events:none;transform-origin:0 0;will-change:transform;";
    target?.appendChild(el);
    const r = createRoot(el);
    r.render(latest.current);
    node.current = el;
    root.current = r;
    return () => {
      if (root.current === r) root.current = null;
      if (node.current === el) node.current = null;
      el.remove();
      setTimeout(() => r.unmount(), 0); // after React's current render/commit, never during it
    };
  }, [target]);

  useLayoutEffect(() => {
    root.current?.render(inner);
  }, [inner]);

  useFrame(() => {
    const g = group.current;
    const el = node.current;
    if (!g || !el) return;
    v.setFromMatrixPosition(g.matrixWorld);
    camera.getWorldPosition(cam);
    const dist = v.distanceTo(cam);
    v.project(camera);
    if (v.z < -1 || v.z > 1) {
      el.style.display = "none"; // behind the camera
      return;
    }
    el.style.display = "";
    const x = (v.x * 0.5 + 0.5) * size.width;
    const y = (-v.y * 0.5 + 0.5) * size.height;
    let scale = 1;
    if (distanceFactor !== undefined && (camera as THREE.PerspectiveCamera).isPerspectiveCamera) {
      const fov = ((camera as THREE.PerspectiveCamera).fov * Math.PI) / 180;
      scale = distanceFactor / (2 * Math.tan(fov / 2) * dist);
    }
    const far = (camera as THREE.PerspectiveCamera).far || 1000;
    const [hi, lo] = zIndexRange;
    el.style.zIndex = String(Math.round(hi - (Math.min(dist, far) / far) * (hi - lo)));
    el.style.transform = `translate3d(${x}px,${y}px,0) scale(${scale})`;
  });

  return <group ref={group} position={position} />;
}
