# London Street Starter — free sample from Assets for three.js

Two complete buildings and six props. The two buildings are already assembled: each is ONE GLB per detail level, built from 31 unique components between them (the terrace house places 38 parts, the restaurant 31). The six props are separate models you can move freely.

## Run the example

Browsers block GLB loading from file://, so serve the folder first:

```sh
npx serve .        # or: python3 -m http.server 8000
```

then open example.html. Everything loads from this folder except three.js itself, which comes from the jsDelivr CDN (see the importmap in example.html). 1 unit = 1 metre, +Y up, fronts face +Z.

## Files

- `buildings/<id>/<level>-<id>.glb` and `props/<id>/<level>-<id>.glb`: meshopt-compressed + quantised (three.js: `new GLTFLoader().setMeshoptDecoder(MeshoptDecoder)`)
- `*-uncompressed/`: the same models without meshopt or quantisation, for tools that cannot read them
- `ground/street-ground.glb`: a plain pavement + road surface
- `catalogue.json`: sizes, triangle counts and draw calls per level

## What the paid packs add

- **London terraced houses** (https://assetsforthreejs.com/packs/london-terraced-houses/): every wall, bay, sash window, door, basement, roof and extension as its own model, plus ten assembled terraces and colourways, so you can build whole streets
- **London shopfronts** (https://assetsforthreejs.com/packs/london-shopfronts/): traditional and modern frames, fascias, glazing, awnings, signs and lettering, with corner and parade assemblies
- **London heritage shops and cafés** (https://assetsforthreejs.com/packs/london-heritage-shops-and-cafes/): East End shops with tiled interiors you see through the glass, corner shops at 60°, 90° and 120°, roller shutters, and a generator for 17 shops
- **Georgian, Regency and mansion housing** (https://assetsforthreejs.com/packs/georgian-regency-mansion-housing/): Georgian and stucco terraces, mansion blocks, Art Deco flats and a mews, with terrace ends and a street generator
- **London high streets bundle** (https://assetsforthreejs.com/london-high-streets/): shopfronts, pubs, East London fronts and heritage shops together for a complete high street

Licence: LICENCE.txt (commercial use included). Support: hello@assetsforthreejs.com
