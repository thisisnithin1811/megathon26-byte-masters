// London Street Starter: two ready-assembled buildings, six movable props and a street.
// Serve this folder (npx serve . / python3 -m http.server) and open example.html.
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const LAYOUT = {"buildings":[{"id":"london-residential-benchmark"},{"id":"london-shopfronts-restaurant"}],"props":[{"id":"london-residential-gate-spear","near":0,"at":[-4.2,0.9],"rotY":0},{"id":"london-residential-railing-spear-short","near":0,"at":[-3.45,0.9],"rotY":0},{"id":"london-shopfronts-cafe-table","near":1,"at":[-1.2,1.6],"rotY":0},{"id":"london-shopfronts-cafe-chair","near":1,"at":[-1.75,1.6],"rotY":1.5707963267948966},{"id":"london-shopfronts-a-board","near":1,"at":[1.4,2.4],"rotY":0.3},{"id":"london-shopfronts-planter-box","near":1,"at":[2.2,0.5],"rotY":0}],"ground":"ground/street-ground.glb"};

const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.setSize(innerWidth, innerHeight);
renderer.shadowMap.enabled = true;
document.body.appendChild(renderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color(0xc9d3dc);
scene.add(new THREE.HemisphereLight(0xdfe8f2, 0x6b6458, 1.4));
const sun = new THREE.DirectionalLight(0xfff1dc, 2.2);
sun.position.set(-12, 22, 18); sun.castShadow = true;
sun.shadow.mapSize.set(2048, 2048); Object.assign(sun.shadow.camera, { left: -20, right: 20, top: 20, bottom: -20 });
scene.add(sun);

const camera = new THREE.PerspectiveCamera(45, innerWidth / innerHeight, 0.1, 500);
camera.position.set(6, 6, 22);
const controls = new OrbitControls(camera, renderer.domElement);
controls.target.set(0, 4, 0); controls.update();

const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
const load = async url => { const g = await loader.loadAsync(url); g.scene.traverse(o => { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } }); return g.scene; };
const street = new THREE.Group(); scene.add(street);
let current = 'medium';
const status = document.getElementById('status');

async function build(level) {
  street.clear();
  street.add(await load(LAYOUT.ground));
  // Buildings side by side, fronts on z = 0, the row centred on x = 0.
  const buildings = await Promise.all(LAYOUT.buildings.map(b => load(`buildings/${b.id}/${level}-${b.id}.glb`)));
  const boxes = buildings.map(m => new THREE.Box3().setFromObject(m));
  const total = boxes.reduce((w, b) => w + (b.max.x - b.min.x), 0);
  let x = -total / 2; const fronts = [];
  buildings.forEach((m, i) => {
    const b = boxes[i]; const w = b.max.x - b.min.x;
    m.position.set(x - b.min.x, -b.min.y, -b.max.z);
    fronts.push(new THREE.Vector3(x + w / 2, 0, 0)); x += w;
    street.add(m);
  });
  // Props are separate models: move, copy or remove them freely.
  for (const p of LAYOUT.props) {
    const m = await load(`props/${p.id}/${level}-${p.id}.glb`);
    const f = fronts[p.near];
    m.position.set(f.x + p.at[0], 0, f.z + p.at[1]); m.rotation.y = p.rotY;
    m.name = p.id; street.add(m);
  }
  current = level;
}
document.querySelectorAll('input[name=lod]').forEach(r => r.addEventListener('change', () => build(r.value)));
await build('medium');
addEventListener('resize', () => { camera.aspect = innerWidth / innerHeight; camera.updateProjectionMatrix(); renderer.setSize(innerWidth, innerHeight); });
renderer.setAnimationLoop(() => { controls.update(); renderer.render(scene, camera); status.textContent = `${current}: ${renderer.info.render.triangles.toLocaleString()} triangles, ${renderer.info.render.calls} draw calls`; });
window.__ready = true;
