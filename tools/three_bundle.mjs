// Makes project_hybrid/web/vendor/three.js: the parts of three.js that the dashboard uses, in one file.
// Only needed when you want a newer three.js or another part of it:
//   npm install three@0.188.0 esbuild
//   node tools/three_bundle.mjs
import { build } from 'esbuild';

await build({
  stdin: {
    resolveDir: process.cwd(),
    contents: `
      export {
        BackSide, BoxGeometry, BufferAttribute, BufferGeometry, CanvasTexture, Color, CylinderGeometry, DirectionalLight, DoubleSide,
        Float32BufferAttribute, Fog, Group, InstancedMesh, LatheGeometry, Matrix4, Mesh, MeshBasicMaterial, MeshPhysicalMaterial, MeshStandardMaterial, NeutralToneMapping,
        NoColorSpace, PCFShadowMap, PerspectiveCamera, PlaneGeometry, PMREMGenerator, Raycaster, RepeatWrapping, Scene,
        SphereGeometry, SRGBColorSpace, Texture, Vector2, Vector3, WebGLRenderer,
      } from 'three';
      export { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';`,
  },
  bundle: true, minify: true, format: 'esm', target: 'es2022', legalComments: 'inline',
  outfile: 'project_hybrid/web/vendor/three.js',
});
